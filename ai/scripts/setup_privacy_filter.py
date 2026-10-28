"""고정된 OpenAI Privacy Filter 파일을 준비한다. 원격 Python 코드는 실행하지 않는다."""

import json

from .setup_local_model import ROOT, download

REPOSITORY = "openai/privacy-filter"
REVISION = "7ffa9a043d54d1be65afb281eddf0ffbe629385b"
# transformers 토큰 분류 로딩에 필요한 파일만 받는다(ONNX·original 체크포인트 제외).
ASSETS = {
    "config.json": "b2b26a4a4a000639ad30b0c264adbefe365bdb567fbd7bb27303b8c438375bd1",
    "tokenizer_config.json": (
        "6c14af9ce1a284d3c3c5146b26efe4cd589c68e1dd4e9d94455606ec911ba774"
    ),
    "tokenizer.json": (
        "0614fe83cadab421296e664e1f48f4261fa8fef6e03e63bb75c20f38e37d07d3"
    ),
    "model.safetensors": (
        "06f66b87650b988b04e218285f9fe3df6a4943416b6ffa8171f07bc56cf12a9d"
    ),
}


def main():
    folder = ROOT / "models" / "privacy-filter"
    for name, digest in ASSETS.items():
        download(
            f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}",
            folder / name,
            digest,
        )
    manifest = {
        "repository": REPOSITORY,
        "revision": REVISION,
        "license": "Apache-2.0",
        "files_sha256": dict(ASSETS),
        "decoder": "bioes-strict-argmax-v1",
        "active_model_labels": {"private_person": "PERSON"},
        "optional_model_labels": {
            "private_phone": "PHONE",
            "private_email": "EMAIL",
        },
        "policy": "기관 라벨이 없어 ORGANIZATION은 탐지하지 않는다. "
        "주소·URL·날짜·계좌·비밀값 라벨은 마스킹 대상이 아니므로 버린다.",
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
