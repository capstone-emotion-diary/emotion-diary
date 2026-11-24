"""카카오 공식 kanana-2-3b-instruct 원본을 고정 revision으로 받는다(GGUF 변환용).

공식 GGUF가 없어 llama.cpp의 convert_hf_to_gguf.py로 직접 변환한다(docs/local-only.md).
python -m scripts.download_kanana
"""

import urllib.request

from scripts.setup_local_model import ROOT, download

REPOSITORY = "kakaocorp/kanana-2-3b-instruct"
REVISION = "6a5d7889964c4c590299d16e309eabab1f73f8a9"
# 큰 가중치(LFS)는 SHA-256을 고정한다.
WEIGHTS = {
    "model-00001-of-00002.safetensors": (
        "879fd56f37b7452f34208ea99be40ac2c8ebcd36db636fe953303a753314171d"
    ),
    "model-00002-of-00002.safetensors": (
        "76d38f1e8aff33a43fe038888b9c041cec6d6cbfe735e3368bcea3536b11f186"
    ),
}
# LFS가 아닌 설정·토크나이저 파일은 고정 revision 주소로 받는다.
SMALL = [
    "config.json",
    "generation_config.json",
    "model.safetensors.index.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "chat_template.jinja",
    "LICENSE",
]
SMALL_LIMIT = 20_000_000


def main():
    target = ROOT / "models" / "source" / "kanana-2-3b-instruct"
    base = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/"
    target.mkdir(parents=True, exist_ok=True)
    for name in SMALL:
        with urllib.request.urlopen(base + name, timeout=60) as response:
            data = response.read(SMALL_LIMIT + 1)
        if len(data) > SMALL_LIMIT:
            raise RuntimeError("small_file_too_large")
        (target / name).write_bytes(data)
    for name, sha in WEIGHTS.items():
        download(base + name, target / name, sha)


if __name__ == "__main__":
    main()
