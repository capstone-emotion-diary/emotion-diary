"""OpenAI Privacy Filter(토큰 분류)를 사람 이름 탐지기로 쓰는 선택 경로.

기관 라벨이 없어 ORGANIZATION은 탐지하지 않는다. 전화·이메일은 정규식이 담당하고
contacts 옵션을 켤 때만 정규식이 놓친 지원 형식 연락처를 보완한다.
"""

import hashlib
import json
import os
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path

from .detection import EMAIL, PHONE, Mention, align, rule_mentions, sentences
from .protocol import PrivacyError, fingerprint

ACTIVE = {"private_person": "PERSON"}
CONTACTS = {"private_phone": "PHONE", "private_email": "EMAIL"}
# 그 밖의 범주(주소·URL·날짜·계좌·비밀값)는 마스킹 대상이 아니므로 버린 개수만 남긴다.
FORMATS = {"PHONE": PHONE, "EMAIL": EMAIL}


def decode_bioes(offsets, labels, scores, invalid=None):
    """BIOES 토큰 라벨을 (범주, 시작, 끝, 최소 확률) 구간으로 묶는다.

    argmax는 전이 제약이 없어 B 없이 나온 I/E가 생길 수 있다. 구간은 B 또는 S에서만
    시작하고, 열린 구간과 이어지지 않는 I/E는 버린 뒤 invalid에 개수만 센다.
    """
    if not (len(offsets) == len(labels) == len(scores)):
        raise PrivacyError("invalid_privacy_filter_output", stage="alignment")
    spans = []
    current = None

    def close():
        nonlocal current
        if current is not None:
            spans.append(tuple(current))
            current = None

    for (start, end), label, score in zip(offsets, labels, scores):
        if not (type(start) is int and type(end) is int and 0 <= start <= end):
            raise PrivacyError("invalid_privacy_filter_offset", stage="alignment")
        if start == end:
            continue
        tag, _, category = label.partition("-")
        if label == "O" or tag not in ("B", "I", "E", "S") or not category:
            close()
            continue
        continuing = (
            tag in ("I", "E") and current is not None and current[0] == category
        )
        if continuing:
            current[1] = min(current[1], start)
            current[2] = max(current[2], end)
            current[3] = min(current[3], score)
        elif tag in ("B", "S"):
            close()
            current = [category, start, end, score]
        else:
            close()
            if invalid is not None:
                invalid[0] += 1
            continue
        if tag in ("E", "S"):
            close()
    close()
    return spans


def trim(text, start, end):
    """바이트 단위 토큰의 앞뒤 공백만 제외한다. 조사 등 글자는 자르지 않는다."""
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def windows(count, size):
    """긴 입력을 겹치는 창으로 나눈다. 경계에 걸친 구간은 다음 창이 온전히 본다."""
    if size < 2:
        raise PrivacyError("invalid_privacy_filter_window", stage="detection")
    if count <= size:
        return [(0, count)]
    overlap = max(1, size // 4)
    step = size - overlap
    result = []
    start = 0
    while True:
        end = min(start + size, count)
        result.append((start, end))
        if end == count:
            return result
        start += step


def merge(spans):
    """같은 범주의 겹치는 구간(창 경계 중복)을 하나로 합친다."""
    merged = []
    for kind, start, end, score in sorted(spans, key=lambda s: (s[0], s[1], s[2])):
        if merged and merged[-1][0] == kind and start < merged[-1][2]:
            last = merged[-1]
            merged[-1] = (kind, last[1], max(last[2], end), min(last[3], score))
        else:
            merged.append((kind, start, end, score))
    return sorted(merged, key=lambda s: (s[1], s[2], s[0]))


def candidate_for(text, by_sentence, start, end):
    """원문 구간을 align이 검증할 수 있는 문장·표현·등장 순서 후보로 바꾼다."""
    for sentence in by_sentence:
        offset = sentence["start"]
        if offset <= start and end <= offset + len(sentence["text"]):
            surface = text[start:end]
            locations = [
                offset + m.start()
                for m in re.finditer(re.escape(surface), sentence["text"])
            ]
            return {
                "sentence_id": sentence["sentence_id"],
                "surface": surface,
                "type": "PERSON",
                "occurrence": locations.index(start) + 1,
            }
    raise PrivacyError("privacy_filter_span_crosses_sentence", stage="alignment")


class TransformersBackend:
    """모델 카드의 AutoModelForTokenClassification 방식. 로컬 파일만 읽는다."""

    def __init__(self, directory):
        directory = Path(directory)
        try:
            manifest = json.loads(
                (directory / "manifest.json").read_text(encoding="utf-8")
            )
            expected = manifest["files_sha256"]
            for name, digest in expected.items():
                with (directory / name).open("rb") as file:
                    actual = hashlib.file_digest(file, "sha256").hexdigest()
                if actual != digest:
                    raise PrivacyError(
                        "privacy_filter_checksum_mismatch", stage="detection"
                    )
            self.model_id = manifest["repository"] + "@" + manifest["revision"]
            self.weights_sha256 = expected["model.safetensors"]
        except (OSError, ValueError, KeyError, TypeError):
            raise PrivacyError(
                "invalid_privacy_filter_files", stage="detection"
            ) from None
        # 실행 중 Hub 접근을 막는다. 파일이 없으면 다운로드 대신 실패한다.
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        try:
            import torch
            from transformers import AutoModelForTokenClassification, AutoTokenizer
        except ImportError:
            raise PrivacyError(
                "privacy_filter_dependencies_missing", stage="detection"
            ) from None
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(
                directory, local_files_only=True
            )
            self.model = AutoModelForTokenClassification.from_pretrained(
                directory, local_files_only=True, dtype="auto"
            )
        except Exception:
            raise PrivacyError(
                "privacy_filter_load_failed", stage="detection"
            ) from None
        self.model.eval()
        self.torch = torch
        self.labels = {int(k): v for k, v in self.model.config.id2label.items()}
        self.max_tokens = int(self.tokenizer.model_max_length)

    def encode(self, text):
        encoded = self.tokenizer(
            text,
            return_offsets_mapping=True,
            add_special_tokens=False,
            truncation=False,
        )
        return encoded["input_ids"], [tuple(o) for o in encoded["offset_mapping"]]

    def predict(self, ids):
        torch = self.torch
        with torch.no_grad():
            logits = self.model(
                input_ids=torch.tensor([ids]),
                attention_mask=torch.ones((1, len(ids)), dtype=torch.long),
            ).logits
        if logits.shape != (1, len(ids), len(self.labels)):
            raise PrivacyError("invalid_privacy_filter_output", stage="detection")
        probs = logits.float().softmax(dim=-1)[0]
        if not torch.isfinite(probs).all():
            raise PrivacyError("invalid_privacy_filter_output", stage="detection")
        best = probs.max(dim=-1)
        return (
            [self.labels[int(i)] for i in best.indices],
            [float(p) for p in best.values],
        )


class PrivacyFilterDetector:
    source = "privacy_filter"
    strategy = "token_classification"

    def __init__(
        self,
        backend,
        threshold=0.0,
        contacts=False,
        max_tokens=None,
        keep_all_labels=False,
    ):
        if not 0.0 <= threshold <= 1.0:
            raise PrivacyError("invalid_privacy_filter_threshold")
        self.backend = backend
        self.threshold = threshold
        self.contacts = contacts
        self.max_tokens = max_tokens or backend.max_tokens
        self.model = getattr(backend, "model_id", "unknown") + ":model.safetensors"
        # 탐지 설정이 다르면 같은 request_id를 재사용하지 못하게 판별 키에 넣는다.
        self.prompt_version = (
            f"not_applicable;bioes-strict-argmax-v1;threshold={threshold};"
            f"contacts={'on' if contacts else 'off'};window={self.max_tokens}"
        )
        self.identity = fingerprint(
            {
                "model": self.model,
                "sha256": getattr(backend, "weights_sha256", None),
                "prompt_version": self.prompt_version,
            }
        )
        self.trace = []
        self.metadata = {}
        # 평가 전용: 운영에서 버리는 라벨 구간을 detect() 결과와 분리해 보관한다.
        self.keep_all_labels = keep_all_labels
        self.discarded_mentions = []

    @classmethod
    def from_dir(cls, directory, threshold=0.0, contacts=False, keep_all_labels=False):
        return cls(
            TransformersBackend(directory),
            threshold,
            contacts,
            keep_all_labels=keep_all_labels,
        )

    def _spans(self, text):
        try:
            ids, offsets = self.backend.encode(text)
        except PrivacyError:
            raise
        except Exception:
            raise PrivacyError(
                "privacy_filter_tokenize_failed", stage="detection"
            ) from None
        if len(ids) != len(offsets) or not ids:
            raise PrivacyError("invalid_privacy_filter_output", stage="detection")
        spans = []
        self.invalid_tags = [0]
        for start, end in windows(len(ids), self.max_tokens):
            try:
                labels, scores = self.backend.predict(ids[start:end])
            except PrivacyError:
                raise
            except Exception:
                raise PrivacyError(
                    "privacy_filter_inference_failed", stage="detection"
                ) from None
            decoded = decode_bioes(
                offsets[start:end], labels, scores, self.invalid_tags
            )
            self.trace.append(
                {"window": [start, end], "tokens": end - start, "spans": len(decoded)}
            )
            spans.extend(decoded)
        result = []
        for kind, start, end, score in spans:
            if end > len(text):
                raise PrivacyError("invalid_privacy_filter_offset", stage="alignment")
            start, end = trim(text, start, end)
            if start < end:
                result.append((kind, start, end, score))
        return merge(result)

    def detect(self, text):
        self.trace = []
        self.discarded_mentions = []
        discarded = Counter()
        discarded_spans = []
        protected = rule_mentions(text)
        persons, contacts = [], []
        below = 0
        for kind, start, end, score in self._spans(text):
            if kind in ACTIVE or kind in CONTACTS:
                if score < self.threshold:
                    below += 1
                    continue
            if kind in ACTIVE:
                persons.append((start, end))
            elif kind in CONTACTS and self.contacts:
                contacts.append((CONTACTS[kind], start, end))
            else:
                discarded[kind] += 1
                if self.keep_all_labels:
                    discarded_spans.append((kind, start, end))
        events = []
        # 이름 구간은 기존 align 검증을 그대로 통과해야 한다.
        by_sentence = sentences(text)
        candidates = []
        for start, end in persons:
            if any(a <= start and end <= b for _, a, b, _ in protected):
                events.append(
                    {"event": "suppressed_inside_contact", "start": start, "end": end}
                )
                continue
            candidates.append(candidate_for(text, by_sentence, start, end))
        mentions = [
            replace(m, raw_label="private_person") if m.source == self.source else m
            for m in align(text, candidates, source=self.source, audit=events)
        ]
        raw_contacts = {value: key for key, value in CONTACTS.items()}
        added = 0
        for kind, start, end in contacts:
            if any(a < end and start < b for _, a, b, _ in protected):
                events.append({"event": "covered_by_rule", "start": start, "end": end})
                continue
            if not FORMATS[kind].fullmatch(text[start:end]):
                # 지원 형식 밖이면 토큰으로 바꿀 수 없으므로 원문이 넘어가지 않게 멈춘다.
                self.trace.append(
                    {
                        "event": "unsupported_contact_format",
                        "type": kind,
                        "start": start,
                        "length": end - start,
                    }
                )
                raise PrivacyError(
                    "privacy_filter_unsupported_contact", stage="detection"
                )
            mentions.append(
                Mention(
                    "",
                    kind,
                    text[start:end],
                    start,
                    end,
                    self.source,
                    raw_contacts[kind],
                )
            )
            added += 1
        ordered = sorted(mentions, key=lambda m: (m.start, m.end))
        result = []
        last_end = 0
        for mention in ordered:
            if mention.start < last_end:
                raise PrivacyError("overlapping_mentions", stage="alignment")
            result.append(
                Mention(
                    f"m{len(result) + 1}",
                    mention.type,
                    mention.surface,
                    mention.start,
                    mention.end,
                    mention.source,
                    mention.raw_label,
                )
            )
            last_end = mention.end
        self.metadata = {
            "discarded_labels": dict(sorted(discarded.items())),
            "below_threshold": below,
            "invalid_bioes_tags": self.invalid_tags[0],
            "contacts_added": added,
            "windows": len([t for t in self.trace if "window" in t]),
        }
        self.trace.append({"alignment_events": events})
        self.discarded_mentions = [
            Mention(
                f"x{index}", "OTHER", text[start:end], start, end, self.source, label
            )
            for index, (label, start, end) in enumerate(discarded_spans, 1)
        ]
        return result
