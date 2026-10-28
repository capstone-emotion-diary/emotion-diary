"""검증된 Android 모델 묶음에 PC 기준 토큰 ID·벡터를 추가한다. 합성 입력만 사용."""

import argparse
import json
from pathlib import Path

from privacy_memory.semantic import E5Embedder
from scripts.export_android_models import digest, verify_parity


def prepare(e5_directory, models_directory):
    manifest = json.loads((models_directory / "manifest.json").read_text())
    required = {"e5.onnx", "e5-normalizer.model", "e5-tokenizer.model", "qwen.gguf"}
    if set(manifest["files"]) != required:
        raise ValueError("invalid_android_model_manifest")
    for name, expected in manifest["files"].items():
        if digest(models_directory / name) != expected:
            raise ValueError("android_model_checksum_mismatch")
    encoder = E5Embedder(e5_directory, model_file="model.onnx")
    if digest(e5_directory / "model.onnx") != manifest["files"]["e5.onnx"]:
        raise ValueError("android_reference_model_mismatch")
    tokenizer = e5_directory / "tokenizer.json"
    verify_parity(tokenizer, models_directory)
    cases = json.loads((models_directory / "tokenizer-parity.json").read_text())
    for case in cases:
        query = case["text"].startswith("query: ")
        prefix = "query: " if query else "passage: "
        case["query"] = query
        case["input"] = case["text"][len(prefix) :]
        case["vector"] = (
            encoder.embed_query(case["input"])
            if query
            else encoder.embed(case["input"])
        )
    result = {
        "version": 1,
        "reference": "PC HF tokenizer + ONNX CPU; synthetic inputs",
        "encoder_identity": encoder.identity,
        "files": manifest["files"],
        "cases": cases,
        "minimum_cosine": 0.9999,
        "maximum_absolute_error": 0.001,
    }
    (models_directory / "device-parity.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return len(cases)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--e5-dir", type=Path, required=True)
    parser.add_argument("--models-dir", type=Path, required=True)
    args = parser.parse_args()
    count = prepare(args.e5_dir, args.models_dir)
    print(json.dumps({"status": "prepared", "device_parity_cases": count}))


if __name__ == "__main__":
    main()
