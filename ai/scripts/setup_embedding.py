"""고정된 공식 E5 ONNX 파일을 models 아래에 준비한다."""

import argparse
import json

from .setup_local_model import ROOT, download, pinned_file_sha256

REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
FILES = {
    "model_qint8_avx512_vnni.onnx": "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88",
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", choices=["pc", "arm64", "portable"], default="pc")
    args = parser.parse_args()
    files = dict(FILES)
    folder = ROOT / "models" / "multilingual-e5-small"
    if args.variant != "pc":
        filename = "model_qint8_arm64.onnx" if args.variant == "arm64" else "model.onnx"
        files = {
            "tokenizer.json": FILES["tokenizer.json"],
            filename: (
                "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665"
                if args.variant == "portable"
                else pinned_file_sha256(
                    "intfloat/multilingual-e5-small", REVISION, "onnx/" + filename
                )
            ),
        }
        folder = folder.with_name("multilingual-e5-small-" + args.variant)
    for filename, digest in files.items():
        download(
            f"https://huggingface.co/intfloat/multilingual-e5-small/resolve/{REVISION}/onnx/{filename}",
            folder / filename,
            digest,
        )
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "repository": "intfloat/multilingual-e5-small",
                "revision": REVISION,
                "files_sha256": files,
                "license": "MIT",
                "pooling": "attention_mask_mean_then_l2",
                "prefixes": {"query": "query: ", "document": "passage: "},
            },
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
