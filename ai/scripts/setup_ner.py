"""고정된 한국어 NER 파일을 준비한다. 원격 Python 코드는 실행하지 않는다."""

import json

from .setup_local_model import ROOT, download

REVISION = "1e75c01e707232401883cf364151bbe2e560c708"
ASSETS = {
    "config.json": (
        "config.json",
        "65b1c2e17c4eb6d4f5be29e4374784a03c7b886229af948757e55f3b79444a23",
    ),
    "tokenizer.json": (
        "onnx/tokenizer.json",
        "9bc85a2412ae3694bffac69cb152a9aafd59fd0357e540a343fa9daa62099c38",
    ),
    "model.onnx": (
        "onnx/model.onnx",
        "7794bdaa2daaa524d1e7f5e4f80e6b62c6fe3bf36d7a9175f4cd4c011837ddc3",
    ),
    "model_int8.onnx": (
        "onnx/model_int8.onnx",
        "53cd2da73867d0a66ea2bec70b582d164115803788438bd63fd8a9ed365868e7",
    ),
}


def main():
    folder = ROOT / "models" / "korean-pii-ner"
    for target, (source, digest) in ASSETS.items():
        download(
            f"https://huggingface.co/atonlee/koelectra-ko-pii-ner/resolve/{REVISION}/{source}",
            folder / target,
            digest,
        )
    manifest = {
        "repository": "atonlee/koelectra-ko-pii-ner",
        "revision": REVISION,
        "license": "Apache-2.0",
        "files_sha256": {name: digest for name, (_, digest) in ASSETS.items()},
        "decoder": "bio-codepoint-v1",
        "active_model_labels": {"NAME": "PERSON", "ORGANIZATION": "ORGANIZATION"},
        "policy": "Project policy masks ORGANIZATION; does not inherit the model card tier routing.",
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
