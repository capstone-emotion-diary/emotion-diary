"""로컬 전용 모드의 대화 모델과 llama.cpp 실행 엔진을 작업 폴더에 준비한다.

공식 배포 파일만 고정 revision·SHA-256으로 받는다. 전역 설치하지 않는다.
python -m scripts.setup_local_chat_model --model qwen3-4b
"""

import argparse
import json
import platform
import zipfile

from scripts.setup_local_model import BINARY_SHA, RELEASE, ROOT, download

# 이름: (저장소, revision, 파일, SHA-256)
MODELS = {
    "qwen3-4b": (
        "Qwen/Qwen3-4B-GGUF",
        "bc640142c66e1fdd12af0bd68f40445458f3869b",
        "Qwen3-4B-Q4_K_M.gguf",
        "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5",
    ),
    # llama.cpp 공식 조직의 변환본. Gemma 이용 약관이 적용된다.
    "gemma3-4b": (
        "ggml-org/gemma-3-4b-it-GGUF",
        "d0976223747697cb51e056d85c532013931fe52e",
        "gemma-3-4b-it-Q4_K_M.gguf",
        "882e8d2db44dc554fb0ea5077cb7e4bc49e7342a1f0da57901c0802ea21a0863",
    ),
}


def prepare_runtime():
    if platform.system() != "Windows" or platform.machine().lower() not in (
        "amd64",
        "x86_64",
    ):
        raise SystemExit(
            "Windows x64용 도구다. 다른 환경에서는 --model-only와 공식 llama.cpp 빌드를 사용한다."
        )
    destination = ROOT / "vendor" / "llama.cpp" / RELEASE
    if (destination / "llama-server.exe").exists():
        print(json.dumps({"status": "runtime_present", "release": RELEASE}))
        return
    archive = ROOT / "vendor" / f"llama-{RELEASE}-win-cpu-x64.zip"
    download(
        f"https://github.com/ggml-org/llama.cpp/releases/download/{RELEASE}/llama-{RELEASE}-bin-win-cpu-x64.zip",
        archive,
        BINARY_SHA,
    )
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zipped:
        for member in zipped.infolist():
            path = (destination / member.filename).resolve()
            if not path.is_relative_to(destination.resolve()):
                raise RuntimeError("invalid_archive_path")
        zipped.extractall(destination)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=list(MODELS), default="qwen3-4b")
    parser.add_argument(
        "--model-only", action="store_true", help="실행 엔진 없이 모델만 다운로드"
    )
    args = parser.parse_args()
    if not args.model_only:
        prepare_runtime()
    repository, revision, model_file, model_sha = MODELS[args.model]
    download(
        f"https://huggingface.co/{repository}/resolve/{revision}/{model_file}",
        ROOT / "models" / model_file,
        model_sha,
    )
    manifest = {
        "model": repository,
        "revision": revision,
        "file": model_file,
        "sha256": model_sha,
        "runtime_release": RELEASE,
        "runtime_sha256": BINARY_SHA,
        "purpose": "local_only_conversation",
        "note": "다운로드 검증 정보이며 대화 품질·Android 실행 검증을 의미하지 않음",
    }
    (ROOT / "models" / (model_file + ".manifest.json")).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
