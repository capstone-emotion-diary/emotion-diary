[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$EngineDir,
    [Parameter(Mandatory)][string]$NerDir,
    [string]$Image = 'capstone-mask-lab',
    [ValidateSet('legacy','input','output','compact','holdout','diary')][string[]]$Mode = @('legacy','compact','input','output'),
    [ValidateRange(1,100)][int]$DutyPercent = 25,
    [ValidateSet('0.65','2')][string]$CpuLimit = '0.65',
    [ValidateSet('1','2')][int]$Threads = 1,
    [ValidateSet('32','256')][int]$UBatch = 32,
    [ValidateRange(1,10)][int]$Iterations = 3,
    [string]$ResultDir = 'runtime/gpu-compare',
    [string]$DiaryModel,
    [ValidateSet('qwen','kanana','exaone')][string]$DiaryJudgeFamily = 'qwen',
    [ValidatePattern('^[0-9a-fA-F]{64}$')][string]$DiaryModelSha,
    [switch]$DiaryDevelopment,
    [ValidateSet('blinded-diary-v1','confirmation-diary-v1','confirmation-diary-120-v1')][string]$DiarySuite = 'blinded-diary-v1',
    [ValidateSet('current','production-combined','combined-int8','combined-fp32','combined-union','combined-klue-fp32')][string]$DiaryFrontend = 'current',
    [ValidateSet('legacy','input','compact','contrast')][string[]]$DiaryFormats,
    [switch]$DiaryNerOnly,
    [switch]$DiaryBothLanes,
    [switch]$DiaryCollisionReview,
    [switch]$DiaryEarlyCollisionReview,
    [ValidateRange(3,4)][int]$MemoryGiB = 3
)

$ErrorActionPreference = 'Stop'
if ($DiaryBothLanes -and $DiaryNerOnly) { throw 'Choose either both diary lanes or the NER-only lane.' }
if (!$PSBoundParameters.ContainsKey('ResultDir') -and ($CpuLimit -ne '0.65' -or $Threads -ne 1 -or $UBatch -ne 32)) {
    $ResultDir = Join-Path $ResultDir "cpu$CpuLimit-t$Threads-ub$UBatch"
}
$ai = (Resolve-Path "$PSScriptRoot/..").Path
$engine = (Resolve-Path $EngineDir).Path
$ner = (Resolve-Path $NerDir).Path
$modelDir = (Resolve-Path "$ai/models").Path
$out = (New-Item -Type Directory -Path $ResultDir -Force).FullName
$revision = (git -C $ai rev-parse HEAD).Trim()
$libPath = '/cuda/llama-b11879:/cuda/cudart-llama-b11879-bin-ubuntu-cuda-12.8-x64:/cuda/openmp/usr/lib/x86_64-linux-gnu:/usr/lib/wsl/lib'

function Read-HostResources {
    $os = Get-CimInstance Win32_OperatingSystem
    $line = nvidia-smi -i 0 --query-gpu=memory.free,temperature.gpu,utilization.gpu,power.draw --format=csv,noheader,nounits
    if ($LASTEXITCODE -ne 0) { throw 'Unable to read host GPU telemetry.' }
    $fields = $line.Split(',')
    [pscustomobject]@{
        timestamp = [DateTime]::UtcNow.ToString('o')
        ramFreeMiB = [int]($os.FreePhysicalMemory / 1024)
        gpuFreeMiB = [int]$fields[0]
        gpuTempC = [int]$fields[1]
        gpuUtilPercent = [int]$fields[2]
        gpuPowerW = $fields[3].Trim()
    }
}

foreach ($format in $Mode) {
    $tag = "$format-duty$DutyPercent"
    $statsFile = Join-Path $out "$tag.host.csv"
    $before = Read-HostResources
    if ($before.ramFreeMiB -lt 3072 -or $before.gpuFreeMiB -lt 2560 -or $before.gpuTempC -ge 80) {
        throw "Insufficient headroom for $tag. $before"
    }
    $before | Export-Csv -NoTypeInformation -Path $statsFile
    $options = @('run','--detach','--name','capstone-mask-gpu-check','--network','none',
        '--gpus','device=0','--cpus',$CpuLimit,'--memory',"${MemoryGiB}g",'--memory-swap',"${MemoryGiB}g",
        '--pids-limit','192','-e',"LD_LIBRARY_PATH=$libPath",'-e','PYTHONPATH=/app',
        '-e','OMP_NUM_THREADS=1','-e','OPENBLAS_NUM_THREADS=1','-e','TOKENIZERS_PARALLELISM=false',
        '--mount',"type=bind,src=$engine,dst=/cuda,readonly",
        '--mount',"type=bind,src=$modelDir,dst=/models,readonly",
        '--mount',"type=bind,src=$ner,dst=/ner,readonly",
        '--mount',"type=bind,src=$ai/scripts,dst=/app/scripts,readonly",
        '--mount',"type=bind,src=$ai/benchmark,dst=/app/benchmark,readonly",
        '--mount',"type=bind,src=$ai/privmask,dst=/app/privmask,readonly",
        '--mount',"type=bind,src=$ai/evaluation,dst=/evaluation,readonly",
        '--mount',"type=bind,src=$out,dst=/out",'--entrypoint','python')
    if ($format -eq 'diary') {
        if ($DutyPercent -ne 100) { throw 'The paired diary comparison uses the unpaced 100% profile.' }
        $jobArgs = @('-m','scripts.evaluate_diary_pipelines','--server','/cuda/llama-b11879/llama-server','--out','/out',
            '--cases',"/evaluation/pipeline-selection/$DiarySuite.json",'--frontend',$DiaryFrontend,
            '--threads',"$Threads",'--ubatch',"$UBatch",'--judge-family',$DiaryJudgeFamily)
        if ($DiaryFrontend -like 'combined-*') {
            $source = (Resolve-Path "$ai/runtime/pipeline-selection/combined-source").Path
            $options += @('--mount',"type=bind,src=$source,dst=/combined-source,readonly",'-e','CAPSTONE_COMBINED_SOURCE=/combined-source')
        }
        if ($DiaryModel) {
            if (!$DiaryModelSha) { throw 'Specify the pinned SHA256 of the requested diary model.' }
            $asset = Get-Item -LiteralPath $DiaryModel -ErrorAction Stop
            $options += @('--mount',"type=bind,src=$($asset.DirectoryName),dst=/diary-models,readonly")
            $jobArgs += @('--gguf',"/diary-models/$($asset.Name)",'--expected-sha256',$DiaryModelSha)
            if (!$DiaryFormats) { $DiaryFormats = @('input','contrast') }
        } elseif ($DiaryDevelopment) {
            $jobArgs += @('--development-cases','/evaluation/linking-holdout-cases.json')
            if (!$DiaryFormats) { $DiaryFormats = @('legacy','contrast') }
        }
        if ($DiaryFormats) { $jobArgs += @('--formats') + $DiaryFormats }
        if ($DiaryCollisionReview) { $jobArgs += '--collision-review' }
        if ($DiaryEarlyCollisionReview) { $jobArgs += '--early-collision-review' }
        if ($DiaryNerOnly) { $jobArgs += '--ner-only' }
        elseif ($DiaryModel -and !$DiaryBothLanes) { $jobArgs += '--gold-only' }
        else { $jobArgs += '--all-ner' }
    } elseif ($format -eq 'holdout') {
        if ($DutyPercent -ne 25) { throw 'The holdout comparison uses the fixed 25% profile.' }
        $jobArgs = @('-m','scripts.evaluate_gpu_holdout','--cases','/evaluation/linking-holdout-cases.json','--server','/cuda/llama-b11879/llama-server','--out','/out','--threads',"$Threads",'--ubatch',"$UBatch",'--formats','legacy','input','output','compact')
    } else {
        $jobArgs = @('-m','scripts.benchmark_local_models','--device','cuda','--threads',"$Threads",'--ubatch',"$UBatch",
            '--gpu-duty-percent',"$DutyPercent",'--server','/cuda/llama-b11879/llama-server',
            '--gguf','/models/Qwen3-1.7B-Q4_K_M.gguf','--e5-dir','/models/multilingual-e5-small-portable',
            '--ner-dir','/ner','--iterations',"$Iterations",'--warmups','1','--profile-only','--profile-cache','query_miss',
            '--request-timeout','120','--source-revision',$revision,'--wire-format',$format,'--out',"/out/$tag.json")
    }
    $id = docker @options $Image @jobArgs
    if ($LASTEXITCODE -ne 0) { throw "Could not launch $tag" }
    try {
        $unsafeSamples = 0
        while ((docker inspect --format '{{.State.Running}}' $id) -eq 'true') {
            Start-Sleep -Seconds 3
            $now = Read-HostResources
            $now | Export-Csv -Append -NoTypeInformation -Path $statsFile
            if ($now.ramFreeMiB -lt 2048 -or $now.gpuFreeMiB -lt 1280 -or $now.gpuTempC -ge 80) {
                $unsafeSamples++
                if ($unsafeSamples -ge 2) { throw "Resource guard stopped $tag. $now" }
            } else { $unsafeSamples = 0 }
        }
        $exitCode = docker inspect --format '{{.State.ExitCode}}' $id
        if ($exitCode -ne '0') { throw "$tag exited with code $exitCode. See $tag.log and its server log." }
        Write-Output "Completed $tag"
    } finally {
        docker logs $id *> (Join-Path $out "$tag.log")
        docker rm --force $id | Out-Null
    }
}
