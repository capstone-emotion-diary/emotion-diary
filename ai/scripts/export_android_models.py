"""검증된 E5/Qwen 파일과 동일 ID의 SentencePiece 자산을 Android로 내보낸다."""

import argparse
import base64
import hashlib
import json
import re
import shutil
from pathlib import Path


def export_tokenizers(tokenizer, directory):
    # 모델 학습 없이 HF Unigram의 점수와 ID를 그대로 보존한다.
    from sentencepiece import sentencepiece_model_pb2 as proto

    data = json.loads(Path(tokenizer).read_text(encoding="utf-8"))
    if (
        data["model"]["type"] != "Unigram"
        or data["model"]["unk_id"] != 3
        or data["normalizer"]["normalizers"][1]
        != {"type": "Replace", "pattern": {"Regex": " {2,}"}, "content": " "}
        or data["pre_tokenizer"]["type"] != "Metaspace"
    ):
        raise ValueError("unsupported_e5_tokenizer")
    model = proto.ModelProto()
    model.trainer_spec.model_type = proto.TrainerSpec.UNIGRAM
    model.trainer_spec.unk_id = 3
    model.trainer_spec.bos_id = 0
    model.trainer_spec.eos_id = 2
    model.trainer_spec.pad_id = 1
    model.trainer_spec.vocab_size = len(data["model"]["vocab"])
    for index, (piece, score) in enumerate(data["model"]["vocab"]):
        item = model.pieces.add(piece=piece, score=score)
        item.type = (
            proto.ModelProto.SentencePiece.UNKNOWN
            if index == 3
            else proto.ModelProto.SentencePiece.CONTROL
            if index in (0, 1, 2, 250001)
            else proto.ModelProto.SentencePiece.NORMAL
        )
    # 문자 정규화와 HF Metaspace 분리를 별도로 실행한다. SP의 공백 제거는 끈다.
    spec = model.normalizer_spec
    spec.name = "identity"
    spec.add_dummy_prefix = False
    spec.remove_extra_whitespaces = False
    spec.escape_whitespaces = False
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "e5-tokenizer.model").write_bytes(model.SerializeToString())
    spec.precompiled_charsmap = base64.b64decode(
        data["normalizer"]["normalizers"][0]["precompiled_charsmap"]
    )
    (directory / "e5-normalizer.model").write_bytes(model.SerializeToString())


def android_ids(text, normalizer, tokenizer):
    """JNI와 같은 전처리. 원본 HF 토크나이저와 배포 전 비교한다."""
    import regex

    if re.search(r"<s>|</s>|<pad>|<unk>|<mask>", text):
        raise ValueError("embedding_reserved_token")
    parts = []
    for grapheme in regex.findall(r"\X", text):
        segments = [grapheme] if len(grapheme.encode("utf-8")) < 6 else grapheme
        parts.extend(normalizer.normalize(segment) for segment in segments)
    normalized = re.sub(" {2,}", " ", "".join(parts))
    meta = normalized.replace(" ", "▁")
    if meta and not meta.startswith("▁"):
        meta = "▁" + meta
    chunks = re.findall(r"▁[^▁]*|[^▁]+", meta)
    ids = [0]
    for chunk in chunks:
        ids.extend(tokenizer.encode(chunk))
    return [*ids, 2]


def verify_parity(tokenizer_path, directory):
    import sentencepiece as spm
    from tokenizers import Tokenizer

    hf = Tokenizer.from_file(str(tokenizer_path))
    hf.no_truncation()
    hf.no_padding()
    normalizer = spm.SentencePieceProcessor(
        model_file=str(directory / "e5-normalizer.model")
    )
    tokenizer = spm.SentencePieceProcessor(
        model_file=str(directory / "e5-tokenizer.model")
    )
    cases = [
        "회사 동료 김민수와 점심을 먹었다",
        "KAIST / 한국과학기술원, 서울대병원",
        "😀김민수와 걔가 왔다 🧑🏽‍💻",
        "  앞 공백  중간   끝 ",
        "줄바꿈\n탭\t전각　공백",
        "ＡＢＣ ① ﬁ e\u0301 가",
        "𐀀𐀁𐀂 unknown\u0378\u0379",
        "",
    ]
    result = []
    for prefix in ("query: ", "passage: "):
        for case in cases:
            text = prefix + case
            ids = android_ids(text, normalizer, tokenizer)
            if ids != hf.encode(text).ids:
                raise ValueError("android_tokenizer_parity_failed")
            result.append({"text": text, "ids": ids})
    (directory / "tokenizer-parity.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return len(result)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--e5-dir", type=Path, required=True)
    parser.add_argument("--gguf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((args.e5_dir / "manifest.json").read_text(encoding="utf-8"))
    models = [
        name
        for name in manifest["files_sha256"]
        if name in ("model_qint8_arm64.onnx", "model.onnx")
    ]
    if len(models) != 1:
        raise ValueError("android_requires_arm64_or_portable_e5")
    for name in ("tokenizer.json", models[0]):
        if digest(args.e5_dir / name) != manifest["files_sha256"][name]:
            raise ValueError("embedding_checksum_mismatch")
    gguf_manifest = json.loads(
        args.gguf.with_name(args.gguf.name + ".manifest.json").read_text(
            encoding="utf-8"
        )
    )
    if digest(args.gguf) != gguf_manifest["sha256"]:
        raise ValueError("identity_model_checksum_mismatch")
    args.out.mkdir(parents=True, exist_ok=True)
    export_tokenizers(args.e5_dir / "tokenizer.json", args.out)
    count = verify_parity(args.e5_dir / "tokenizer.json", args.out)
    for source, filename in [
        (args.e5_dir / models[0], "e5.onnx"),
        (args.gguf, "qwen.gguf"),
    ]:
        shutil.copyfile(source, args.out / filename)
    files = {
        name: digest(args.out / name)
        for name in (
            "e5.onnx",
            "qwen.gguf",
            "e5-tokenizer.model",
            "e5-normalizer.model",
        )
    }
    output = {
        "version": 1,
        "files": files,
        "e5_revision": manifest["revision"],
        "qwen_revision": gguf_manifest["revision"],
        "tokenizer_parity_cases": count,
    }
    (args.out / "manifest.json").write_text(
        json.dumps(output, indent=2), encoding="utf-8"
    )
    print(json.dumps({"status": "exported", "tokenizer_parity_cases": count}))


if __name__ == "__main__":
    main()
