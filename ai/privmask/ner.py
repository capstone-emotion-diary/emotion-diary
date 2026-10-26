"""생성형 LLM과 별도로 선택하는 로컬 토큰 분류 탐지기."""

import hashlib
import json
from pathlib import Path

from .detection import Mention, model_sentences, rule_mentions, sentences
from .protocol import PrivacyError, fingerprint


def decode_bio(text, offsets, labels):
    if len(offsets) != len(labels):
        raise PrivacyError("invalid_ner_output", stage="alignment")
    spans = []
    current = None
    mapped = {"NAME": "PERSON", "ORGANIZATION": "ORGANIZATION"}
    for (start, end), label in zip(offsets, labels):
        if not (
            type(start) is int and type(end) is int and 0 <= start <= end <= len(text)
        ):
            raise PrivacyError("invalid_ner_offset", stage="alignment")
        if start == end:
            continue
        tag, _, category = label.partition("-")
        kind = mapped.get(category)
        continuation = (
            tag == "I"
            and kind is not None
            and current is not None
            and current[0] == kind
            and start >= current[2]
            and not text[current[2] : start].strip()
        )
        if continuation:
            current = (kind, current[1], end)
            continue
        if current is not None:
            spans.append(current)
            current = None
        if kind is not None and tag in ("B", "I"):
            current = (kind, start, end)
    if current is not None:
        spans.append(current)
    return spans


def explicit_mentions(text, spans, audit=None):
    protected = rule_mentions(text)
    combined = list(protected)
    for kind, start, end in spans:
        if kind not in ("PERSON", "ORGANIZATION") or not (
            type(start) is int and type(end) is int and 0 <= start < end <= len(text)
        ):
            raise PrivacyError("invalid_ner_span", stage="alignment")
        if any(a <= start and end <= b for _, a, b, _ in protected):
            if audit is not None:
                audit.append(
                    {"event": "suppressed_inside_contact", "start": start, "end": end}
                )
            continue
        combined.append((kind, start, end, "local_ner_model"))
    ordered = sorted(set(combined), key=lambda value: (value[1], value[2], value[0]))
    result = []
    last_end = 0
    for kind, start, end, source in ordered:
        if start < last_end:
            raise PrivacyError("overlapping_mentions", stage="alignment")
        result.append(
            Mention(f"m{len(result) + 1}", kind, text[start:end], start, end, source)
        )
        last_end = end
    return result


class NERDetector:
    source = "local_ner_model"
    prompt_version = "not_applicable;bio-codepoint-v1"
    strategy = "token_classification"

    def __init__(self, directory, quantized=False):
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError:
            raise PrivacyError("ner_dependencies_missing", stage="detection") from None
        directory = Path(directory)
        self.trace = []
        try:
            manifest = json.loads(
                (directory / "manifest.json").read_text(encoding="utf-8")
            )
            filename = "model_int8.onnx" if quantized else "model.onnx"
            for name in ("config.json", "tokenizer.json", filename):
                with (directory / name).open("rb") as file:
                    actual = (
                        hashlib.file_digest(file, "sha256").hexdigest()
                        if hasattr(hashlib, "file_digest")
                        else hashlib.sha256(file.read()).hexdigest()
                    )
                if actual != manifest["files_sha256"][name]:
                    raise PrivacyError("ner_checksum_mismatch", stage="detection")
            config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
            self.labels = {int(k): value for k, value in config["id2label"].items()}
            self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
            # 실제 길이를 먼저 검사해 모델 입력 뒷부분을 조용히 버리지 않는다.
            self.tokenizer.no_truncation()
            self.tokenizer.no_padding()
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            self.session = ort.InferenceSession(
                str(directory / filename),
                sess_options=options,
                providers=["CPUExecutionProvider"],
            )
            self.input_names = {item.name for item in self.session.get_inputs()}
            self.np = np
            self.model = (
                manifest["repository"] + "@" + manifest["revision"] + ":" + filename
            )
            self.identity = fingerprint(
                {
                    "model": self.model,
                    "sha256": manifest["files_sha256"][filename],
                    "decoder": "bio-codepoint-v1",
                }
            )
        except (OSError, ValueError, KeyError):
            raise PrivacyError("invalid_ner_files", stage="detection") from None

    def detect(self, text):
        self.trace = []
        originals = {s["sentence_id"]: s for s in sentences(text)}
        spans = []
        for view in model_sentences(text):
            original = originals[view["sentence_id"]]
            encoded = self.tokenizer.encode(view["text"])
            if len(encoded.ids) > 512:
                raise PrivacyError("ner_input_too_long", stage="detection")
            np = self.np
            inputs = {
                "input_ids": np.array([encoded.ids], dtype=np.int64),
                "attention_mask": np.array([encoded.attention_mask], dtype=np.int64),
                "token_type_ids": np.array([encoded.type_ids], dtype=np.int64),
            }
            try:
                logits = self.session.run(
                    None, {k: v for k, v in inputs.items() if k in self.input_names}
                )[0]
            except Exception:
                raise PrivacyError("ner_inference_failed", stage="detection") from None
            if (
                logits.shape != (1, len(encoded.ids), len(self.labels))
                or not np.isfinite(logits).all()
            ):
                raise PrivacyError("invalid_ner_output", stage="detection")
            labels = [self.labels[int(i)] for i in logits.argmax(axis=-1)[0]]
            decoded = decode_bio(original["text"], encoded.offsets, labels)
            spans.extend(
                (kind, original["start"] + start, original["start"] + end)
                for kind, start, end in decoded
            )
            self.trace.append(
                {
                    "sentence_id": view["sentence_id"],
                    "tokens": len(encoded.ids),
                    "decoded_spans": decoded,
                }
            )
        audit = []
        result = explicit_mentions(text, spans, audit)
        self.trace.append({"alignment_events": audit})
        return result
