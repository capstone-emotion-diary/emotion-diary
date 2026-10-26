"""고정된 공식 모델과 실행 엔진을 작업 폴더에 준비한다. 전역 설치하지 않는다."""

import argparse
import hashlib
import json
import platform
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVISION = "23749fefcc72300e3a2ad315e1317431b06b590a"
MODEL = "Qwen3-0.6B-Q8_0.gguf"
MODEL_SHA = "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031"
MODELS = {
    "0.6B": ("Qwen/Qwen3-0.6B-GGUF", REVISION, MODEL, MODEL_SHA),
    "1.7B": (
        "Qwen/Qwen3-1.7B-GGUF",
        "90862c4b9d2787eaed51d12237eafdfe7c5f6077",
        "Qwen3-1.7B-Q8_0.gguf",
        "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a",
    ),
    "3.5-0.8B": (
        "ggml-org/Qwen3.5-0.8B-GGUF",
        "4c11520cef475dd40ed72ec4a1e68b26721bd769",
        "Qwen3.5-0.8B-Q8_0.gguf",
        "37ae482d336108d23516fa35e8e0c4126688d81018b87178a18d752a1357814f",
    ),
}
RELEASE = "b11879"
BINARY_SHA = "9d730a9f1636a594d89a3666e44aef8dd6ffcaf1dbcf691eed3aac096bb8f895"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url, target, expected):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and sha256(target) == expected:
        print(
            json.dumps({"status": "verified_existing", "file": target.name}), flush=True
        )
        return
    partial = target.with_name(target.name + ".partial")
    total = 0
    checkpoint = 0
    with (
        urllib.request.urlopen(url, timeout=90) as response,
        partial.open("wb") as file,
    ):
        for chunk in iter(lambda: response.read(1024 * 1024), b""):
            file.write(chunk)
            total += len(chunk)
            if total - checkpoint >= 64 * 1024 * 1024:
                print(
                    json.dumps(
                        {"status": "downloading", "file": target.name, "bytes": total}
                    ),
                    flush=True,
                )
                checkpoint = total
    if sha256(partial) != expected:
        raise RuntimeError("download_checksum_mismatch")
    partial.replace(target)
    print(
        json.dumps(
            {"status": "verified_download", "file": target.name, "bytes": total}
        ),
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model-only", action="store_true", help="Termux/Linux에서도 모델만 다운로드"
    )
    parser.add_argument("--size", choices=list(MODELS), default="0.6B")
    args = parser.parse_args()
    if not args.model_only:
        if platform.system() != "Windows" or platform.machine().lower() not in (
            "amd64",
            "x86_64",
        ):
            parser.error(
                "Windows x64용 도구다. 다른 환경에서는 --model-only와 공식 빌드 안내를 사용한다."
            )
        archive = ROOT / "vendor" / f"llama-{RELEASE}-win-cpu-x64.zip"
        download(
            f"https://github.com/ggml-org/llama.cpp/releases/download/{RELEASE}/llama-{RELEASE}-bin-win-cpu-x64.zip",
            archive,
            BINARY_SHA,
        )
        destination = ROOT / "vendor" / "llama.cpp" / RELEASE
        destination.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as zipped:
            for member in zipped.infolist():
                path = (destination / member.filename).resolve()
                if not path.is_relative_to(destination.resolve()):
                    raise RuntimeError("invalid_archive_path")
            zipped.extractall(destination)
    repository, revision, model_file, model_sha = MODELS[args.size]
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
        "note": "다운로드 검증 정보이며 한국어 정확도·Android 실행 검증을 의미하지 않음",
    }
    (ROOT / "models" / (model_file + ".manifest.json")).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
