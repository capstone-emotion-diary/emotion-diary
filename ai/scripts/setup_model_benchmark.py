"""고정 llama.cpp 소스·Q8→Q4·범용 E5를 재현 가능한 CPU 벤치마크용으로 준비한다."""

import argparse
import json
import shutil
import subprocess
import tarfile
from pathlib import Path

from scripts.setup_local_model import MODELS, ROOT, download, sha256

ENGINE_COMMIT = "c49edf0963a76d5e78b2a7278c9bd5b71d26c84f"
SOURCE_SHA = "6adfe8a9335d289b633ed50a836e5394ea6fbe5808f432e5ad82553cfa81e6a4"
REFERENCE_Q4_SHA = "54c0f1203a724e9f33e76916beab3bdfaffef56cf7b42a93b1bc21319fc0bf97"


def prepare(runtime_directory, existing_bin=None):
    runtime_directory.mkdir(parents=True, exist_ok=True)
    if existing_bin:
        origin = "caller_built_runtime; binary hashes recorded, build not independently verified"
        shutil.copytree(
            existing_bin, runtime_directory / "bin", dirs_exist_ok=True, symlinks=True
        )
    else:
        origin = "built_from_pinned_verified_source_archive"
        archive = runtime_directory / "source.tar.gz"
        download(
            f"https://github.com/ggml-org/llama.cpp/archive/{ENGINE_COMMIT}.tar.gz",
            archive,
            SOURCE_SHA,
        )
        source = runtime_directory / "source"
        if not source.exists():
            temporary = runtime_directory / "unpacked"
            temporary.mkdir(exist_ok=True)
            with tarfile.open(archive) as bundle:
                bundle.extractall(temporary, filter="data")
            children = list(temporary.iterdir())
            if len(children) != 1:
                raise ValueError("invalid_llama_source_archive")
            children[0].rename(source)
        build = runtime_directory / "build"
        subprocess.run(
            [
                "cmake",
                "-S",
                str(source),
                "-B",
                str(build),
                "-DCMAKE_BUILD_TYPE=Release",
                "-DGGML_NATIVE=OFF",
                "-DGGML_OPENMP=OFF",
                "-DLLAMA_OPENSSL=OFF",
                "-DLLAMA_CURL=OFF",
                "-DLLAMA_BUILD_TESTS=OFF",
                "-DLLAMA_BUILD_EXAMPLES=OFF",
                "-DLLAMA_BUILD_UI=OFF",
                "-DLLAMA_USE_PREBUILT_UI=OFF",
            ],
            check=True,
        )
        subprocess.run(
            [
                "cmake",
                "--build",
                str(build),
                "--target",
                "llama-server",
                "llama-quantize",
                "-j",
                "2",
            ],
            check=True,
        )
        shutil.copytree(
            build / "bin", runtime_directory / "bin", dirs_exist_ok=True, symlinks=True
        )
    binary = runtime_directory / "bin" / "llama-quantize"
    repository, revision, filename, source_sha = MODELS["1.7B"]
    q8 = ROOT / "models" / filename
    download(
        f"https://huggingface.co/{repository}/resolve/{revision}/{filename}",
        q8,
        source_sha,
    )
    q4 = q8.with_name(filename.replace("Q8_0", "Q4_K_M"))
    manifest_path = q4.with_name(q4.name + ".manifest.json")
    existing_sha = sha256(q4) if q4.exists() else None
    cached = existing_sha == REFERENCE_Q4_SHA
    if existing_sha and not cached and manifest_path.is_file():
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        cached = (
            previous.get("sha256") == existing_sha
            and previous.get("source_sha256") == source_sha
            and previous.get("engine_commit") == ENGINE_COMMIT
            and previous.get("quantization") == "Q8_0_to_Q4_K_M_requantized"
        )
    if not cached:
        partial = q4.with_name(q4.name + ".partial")
        subprocess.run(
            [
                str(binary.resolve()),
                "--allow-requantize",
                str(q8),
                str(partial),
                "Q4_K_M",
                "2",
            ],
            check=True,
        )
        with partial.open("rb") as stream:
            if stream.read(4) != b"GGUF":
                raise ValueError("benchmark_invalid_quantized_model")
        partial.replace(q4)
    actual_sha = sha256(q4)
    runtime = {
        "engine_commit": ENGINE_COMMIT,
        "runtime_origin": origin,
        "files": {
            p.name: sha256(p)
            for p in sorted((runtime_directory / "bin").iterdir())
            if p.is_file()
        },
    }
    (runtime_directory / "manifest.json").write_text(
        json.dumps(runtime, indent=2), encoding="utf-8"
    )
    manifest = {
        "model": repository,
        "revision": revision,
        "file": q4.name,
        "sha256": actual_sha,
        "reference_q4_sha256": REFERENCE_Q4_SHA,
        "matches_reference_q4": actual_sha == REFERENCE_Q4_SHA,
        "source_file": filename,
        "source_sha256": source_sha,
        "quantization": "Q8_0_to_Q4_K_M_requantized",
        "engine_commit": ENGINE_COMMIT,
        "runtime_origin": origin,
        "quantizer_sha256": sha256(binary),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return q4


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--runtime-dir", type=Path, default=ROOT / "vendor/llama-benchmark"
    )
    parser.add_argument(
        "--existing-bin",
        type=Path,
        help="이미 직접 빌드한 런타임 사용. 소스 빌드 검증과 구분해 기록",
    )
    args = parser.parse_args()
    result = prepare(args.runtime_dir.resolve(), args.existing_bin)
    print(
        json.dumps(
            {
                "status": "prepared",
                "model": str(result),
                "sha256": sha256(result),
                "matches_reference_q4": sha256(result) == REFERENCE_Q4_SHA,
            }
        )
    )


if __name__ == "__main__":
    main()
