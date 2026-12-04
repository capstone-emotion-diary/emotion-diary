# Bedrock API 키 또는 AWS CLI 로그인 프로필로 로컬 대화 서버를 실행합니다.
[CmdletBinding()]
param(
    [string] $ProfileName = 'capstone-management-9101',
    [string] $Region = 'ap-southeast-2',
    [string] $ModelId = 'au.anthropic.claude-sonnet-4-6',
    [string] $PromptVersionArn = $env:CONVERSATION_BEDROCK_PROMPT_ARN,
    [switch] $DirectModel,
    [switch] $EnableMemory,
    [string] $MemoryE5Directory = $env:CONVERSATION_MEMORY_E5_DIR,
    [string] $MemoryE5File = $env:CONVERSATION_MEMORY_E5_FILE,
    [ValidateSet('prompt', 'json_schema')]
    [string] $OutputMode = 'json_schema',
    [ValidateRange(1024, 65535)]
    [int] $Port = 8000,
    [switch] $CheckAccess,
    [ValidateSet('directml', 'cpu')]
    [string] $MemoryE5Device = $(if ($env:CONVERSATION_MEMORY_E5_DEVICE) { $env:CONVERSATION_MEMORY_E5_DEVICE } else { 'directml' })
)

$ErrorActionPreference = 'Stop'
$aiDirectory = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $aiDirectory '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'ai/.venv 가상환경이 없습니다. docs/conversation.md의 설치 절차를 먼저 실행하세요.'
}
$useApiKey = -not [string]::IsNullOrWhiteSpace($env:AWS_BEARER_TOKEN_BEDROCK)
if (-not $useApiKey -and ($env:AWS_ACCESS_KEY_ID -or $env:AWS_SECRET_ACCESS_KEY -or $env:AWS_SESSION_TOKEN)) {
    throw '현재 터미널의 AWS 임시 키가 프로필보다 우선합니다. 키 환경변수가 없는 터미널에서 실행하세요.'
}

$env:PYTHONUTF8 = '1'
if (-not $useApiKey) { $env:AWS_PROFILE = $ProfileName }
$env:AWS_DEFAULT_REGION = $Region
$env:CONVERSATION_PROVIDER = 'bedrock'
$env:CONVERSATION_BEDROCK_REGION = $Region
$env:CONVERSATION_BEDROCK_PROMPT_MEMORY_CONTEXT = 'false'
if ($EnableMemory) {
    $gpuMemory = $MemoryE5Device -eq 'directml'
    $folder = if ($gpuMemory) { 'multilingual-e5-small-portable' } else { 'multilingual-e5-small' }
    if (-not $MemoryE5File) {
        $MemoryE5File = if ($gpuMemory) { 'model.onnx' } else { 'model_qint8_avx512_vnni.onnx' }
    }
    if (-not $MemoryE5Directory) {
        $MemoryE5Directory = Join-Path (Join-Path $aiDirectory 'models') $folder
    }
    if (-not (Test-Path -LiteralPath (Join-Path $MemoryE5Directory 'manifest.json'))) {
        throw "E5 모델과 manifest.json을 준비하세요: $MemoryE5Directory"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $MemoryE5Directory $MemoryE5File))) {
        throw "설정한 E5 모델 파일을 찾을 수 없습니다: $MemoryE5File"
    }
    if ($gpuMemory) {
        & $pythonPath -c "import onnxruntime as ort, sys; sys.exit('DmlExecutionProvider missing: install requirements-memory-directml.txt') if 'DmlExecutionProvider' not in ort.get_available_providers() else None"
        if ($LASTEXITCODE -ne 0) { throw 'PC 서버의 DirectML 실행 환경을 확인하세요.' }
    }
    $env:CONVERSATION_MEMORY_E5_DEVICE = $MemoryE5Device.ToLowerInvariant()
    $env:CONVERSATION_MEMORY_ENABLED = 'true'
    $env:CONVERSATION_MEMORY_E5_DIR = $MemoryE5Directory
    $env:CONVERSATION_MEMORY_E5_FILE = $MemoryE5File
    $env:CONVERSATION_BEDROCK_PROMPT_MEMORY_CONTEXT = 'true'
}
if ($useApiKey -and -not $PromptVersionArn) { $DirectModel = $true }
if ($useApiKey -and -not $DirectModel -and $EnableMemory) {
    throw '관리형 프롬프트의 기억 변수 확인에는 GetPrompt 권한이 있는 AWS 프로필이 필요합니다. API 키로 기억을 사용하려면 -DirectModel을 지정하세요.'
}
if ($DirectModel) {
    $env:CONVERSATION_BEDROCK_PROMPT_ARN = ''
    $env:CONVERSATION_MODEL_NAME = $ModelId
} else {
    $releaseFile = if ($ProfileName -eq 'capstone-management-9101') {
        'prompt-release-9101-dev.json'
    } else {
        'prompt-release-dev.json'
    }
    $releasePath = Join-Path $aiDirectory "runtime\bedrock\$releaseFile"
    if (Test-Path -LiteralPath $releasePath) {
        $release = Get-Content -Raw -LiteralPath $releasePath | ConvertFrom-Json
        if (-not $PromptVersionArn -or $PromptVersionArn -ceq $release.promptVersionArn) {
            $PromptVersionArn = $release.promptVersionArn
            $env:CONVERSATION_BEDROCK_POLICY_DIGEST = [string]$release.policyDigest
            if ($release.supportsMemoryContext) {
                $env:CONVERSATION_BEDROCK_PROMPT_MEMORY_CONTEXT = 'true'
            }
        }
    }
    if (-not $PromptVersionArn) {
        throw 'PromptVersionArn을 지정하거나 프롬프트 동기화로 로컬 release 파일을 만드세요.'
    }
    $promptArnPattern = '^arn:aws(?:-cn|-us-gov)?:bedrock:([a-z0-9-]+):[0-9]{12}:prompt/[A-Za-z0-9]{10}:[1-9][0-9]{0,4}$'
    if ($PromptVersionArn -notmatch $promptArnPattern -or $Matches[1] -ne $Region) {
        throw '프롬프트 ARN은 요청 리전과 같은 리전의 번호 버전이어야 합니다.'
    }
    $env:CONVERSATION_BEDROCK_PROMPT_ARN = $PromptVersionArn
    $env:CONVERSATION_MODEL_NAME = ''
}
$env:CONVERSATION_BEDROCK_OUTPUT_MODE = $OutputMode
if ($OutputMode -eq 'json_schema' -and -not $env:CONVERSATION_TIMEOUT_SECONDS) {
    $env:CONVERSATION_TIMEOUT_SECONDS = '120'
}

# API 키는 SDK가 환경에서 읽는다. STS는 프로필 인증에만 사용한다.
$credentialCheck = @'
import json
import os
import sys
from contextlib import closing

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

try:
    session = boto3.Session()
    if os.environ.get("AWS_BEARER_TOKEN_BEDROCK", "").strip():
        if sys.argv[1] == "check":
            with closing(session.client(
                "bedrock-runtime",
                region_name=os.environ["CONVERSATION_BEDROCK_REGION"],
                config=Config(connect_timeout=5, read_timeout=60, retries={"total_max_attempts": 1}),
            )) as runtime:
                runtime.converse(
                    modelId=sys.argv[2],
                    messages=[{"role": "user", "content": [{"text": "OK"}]}],
                    inferenceConfig={"maxTokens": 1},
                )
            print("Bedrock model invocation OK")
        sys.exit(0)
    client = session.client(
        "sts",
        config=Config(
            connect_timeout=5,
            read_timeout=10,
            retries={"total_max_attempts": 1},
        ),
    )
    try:
        identity = client.get_caller_identity()
    finally:
        client.close()
    prompt_arn = os.environ.get("CONVERSATION_BEDROCK_PROMPT_ARN", "")
    if os.environ.get("CONVERSATION_MEMORY_ENABLED") == "true" and prompt_arn:
        identifier, version = prompt_arn.rsplit(":", 1)
        prompt_client = session.client("bedrock-agent", config=Config(
            connect_timeout=5, read_timeout=10, retries={"total_max_attempts": 1}))
        try:
            prompt = prompt_client.get_prompt(promptIdentifier=identifier, promptVersion=version)
        finally:
            prompt_client.close()
        variant = next(v for v in prompt["variants"] if v["name"] == prompt["defaultVariant"])
        variables = {v["name"] for v in variant["templateConfiguration"]["chat"]["inputVariables"]}
        if "memory_context" not in variables:
            print("기억 기능은 memory_context 변수가 있는 새 프롬프트 버전 ARN이 필요합니다.", file=sys.stderr)
            sys.exit(2)
    print(json.dumps({"aws_authentication": "ok", "account": identity["Account"]}))
except (BotoCoreError, ClientError) as exc:
    print("AWS 인증 실패: " + type(exc).__name__, file=sys.stderr)
    sys.exit(2)
'@
$checkMode = if ($CheckAccess) { 'check' } else { 'start' }
& $pythonPath -c $credentialCheck $checkMode $ModelId
if ($LASTEXITCODE -ne 0) {
    if ($useApiKey) { throw 'Bedrock API 키의 유효 기간, 리전과 모델 호출 권한을 확인하세요.' }
    throw "AWS 인증을 확인하세요: aws login --profile $ProfileName --region $Region"
}
if ($CheckAccess) {
    if ($useApiKey) { return }
    Write-Host 'AWS 인증 확인 완료. 모델 호출 가능 여부는 별도 실제 호출로 확인해야 합니다.'
    return
}

# 로컬 API 인증 토큰은 Git에서 제외되는 runtime 폴더에만 저장합니다.
if (-not $env:CONVERSATION_SERVER_TOKEN) {
    $tokenPath = Join-Path $aiDirectory 'runtime\bedrock\server-token.txt'
    if (-not (Test-Path -LiteralPath $tokenPath)) {
        $tokenDirectory = Split-Path -Parent $tokenPath
        New-Item -ItemType Directory -Path $tokenDirectory -Force | Out-Null
        $tokenBytes = New-Object byte[] 32
        $randomSource = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $randomSource.GetBytes($tokenBytes) } finally { $randomSource.Dispose() }
        [IO.File]::WriteAllText(
            $tokenPath,
            [Convert]::ToBase64String($tokenBytes),
            [Text.UTF8Encoding]::new($false)
        )
    }
    $env:CONVERSATION_SERVER_TOKEN = [IO.File]::ReadAllText($tokenPath).Trim()
}
if ($env:CONVERSATION_SERVER_TOKEN.Length -lt 16) {
    throw 'CONVERSATION_SERVER_TOKEN은 16자 이상이어야 합니다.'
}

if ($useApiKey) { Write-Host "Bedrock API 키 인증 / 리전: $Region" }
else { Write-Host "프로필: $ProfileName / 리전: $Region" }
if ($DirectModel) { Write-Host "모델: $ModelId" } else { Write-Host "관리형 프롬프트: $PromptVersionArn" }
Write-Host "로컬 서버: http://127.0.0.1:$Port / 중지: Ctrl+C"
Push-Location $aiDirectory
try {
    & $pythonPath -m uvicorn main:app --host 127.0.0.1 --port $Port --workers 1 --no-access-log
    if ($LASTEXITCODE -ne 0) { throw '로컬 대화 서버가 정상적으로 실행되지 않았습니다.' }
} finally {
    Pop-Location
}
