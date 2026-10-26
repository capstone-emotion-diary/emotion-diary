"""고정된 공식 E5 ONNX 파일을 models 아래에 준비한다."""

import json

from .setup_local_model import ROOT, download

REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
FILES = {
    "model_qint8_avx512_vnni.onnx": "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88",
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
}


def main():
    folder = ROOT / "models" / "multilingual-e5-small"
    for filename, digest in FILES.items():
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
                "files_sha256": FILES,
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
