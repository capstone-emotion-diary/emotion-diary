"""고정 공식 Q8 파일을 검증한 llama.cpp 실행 파일로 명시적으로 재양자화한다."""

import argparse
import ctypes
import hashlib
import json
import os
import subprocess
import zipfile
from pathlib import Path

from .setup_local_model import BINARY_SHA, MODELS, RELEASE, sha256


def ascii_argument(path):
    path = Path(path).resolve()
    if os.name != "nt":
        return str(path)
    relative = os.path.relpath(path, Path.cwd())
    if relative.isascii():
        return relative
    # 이 Windows llama.cpp 배포의 narrow argv가 한글 경로를 손상시키는 문제를 피한다.
    value = ctypes.create_unicode_buffer(32768)
    if not ctypes.windll.kernel32.GetShortPathNameW(str(path), value, len(value)):
        raise ValueError("model_short_path_unavailable")
    return value.value


def quantize(source, runtime_directory, archive, out):
    if os.name != "nt":
        raise ValueError("quantizer_archive_is_windows_only")
    if out.exists() or source.resolve() == out.resolve():
        raise ValueError("quantization_output_exists")
    repository, revision, filename, expected = MODELS["1.7B"]
    if sha256(source) != expected or sha256(archive) != BINARY_SHA:
        raise ValueError("quantization_source_checksum_mismatch")
    # Verify all DLLs as well as the executable against the pinned release archive.
    with zipfile.ZipFile(archive) as bundle:
        for item in bundle.infolist():
            if item.is_dir():
                continue
            target = (runtime_directory / item.filename).resolve()
            if not target.is_relative_to(runtime_directory.resolve()):
                raise ValueError("invalid_archive_path")
            if sha256(target) != hashlib.sha256(bundle.read(item)).hexdigest():
                raise ValueError("quantizer_runtime_checksum_mismatch")
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_name(out.name + ".partial")
    # The parent exists, so only the final ASCII filename is appended to its short path.
    output_argument = str(Path(ascii_argument(out.parent)) / partial.name)
    binary = runtime_directory / (
        "llama-quantize.exe" if os.name == "nt" else "llama-quantize"
    )
    result = subprocess.run(
        [
            ascii_argument(binary),
            "--allow-requantize",
            ascii_argument(source),
            output_argument,
            "Q4_K_M",
        ],
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise ValueError("identity_quantization_failed")
    partial.replace(out)
    manifest = {
        "model": repository,
        "revision": revision,
        "file": out.name,
        "sha256": sha256(out),
        "source_file": filename,
        "source_sha256": expected,
        "runtime_release": RELEASE,
        "runtime_sha256": BINARY_SHA,
        "quantization": "Q8_0_to_Q4_K_M_requantized",
        "note": "공식 Q4 배포 파일이 아닌 로컬 재양자화. FP16 직접 양자화와 품질이 같다고 가정하지 않는다.",
    }
    out.with_name(out.name + ".manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--runtime-dir", type=Path, required=True)
    parser.add_argument("--runtime-archive", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = quantize(args.source, args.runtime_dir, args.runtime_archive, args.out)
    print(json.dumps({"status": "quantized", "sha256": result["sha256"]}))


if __name__ == "__main__":
    main()
