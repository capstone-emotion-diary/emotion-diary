"""raw_label과 평가 전용 keep_all_labels가 운영 결과를 바꾸지 않는지 확인한다."""

import random

import pytest
from test_privacy_filter import FakeBackend, entity

from privmask.detection import Mention
from privmask.local import LocalStore, MaskingEngine
from privmask.ner import NERDetector, decode_bio, decode_bio_raw
from privmask.privacy_filter import PrivacyFilterDetector


def legacy_decode_bio(text, offsets, labels):
    """분리 전 decode_bio 구현. 새 구현과 결과가 같아야 한다."""
    spans = []
    current = None
    mapped = {"NAME": "PERSON", "ORGANIZATION": "ORGANIZATION"}
    for (start, end), label in zip(offsets, labels):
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


def char_offsets(text):
    return [(i, i + 1) for i, c in enumerate(text) if not c.isspace()]


def test_to_dict_excludes_raw_label():
    mention = Mention("m1", "PERSON", "가", 0, 1, "local_ner_model", "NAME")
    assert mention.to_dict() == {
        "mention_id": "m1",
        "type": "PERSON",
        "surface": "가",
        "start": 0,
        "end": 1,
        "source": "local_ner_model",
    }
    assert Mention("m1", "PERSON", "가", 0, 1, "rule").raw_label is None


def test_decode_bio_raw_keeps_every_category():
    text = "가나 다라 마"
    labels = ["B-NAME", "I-NAME", "B-PLACE", "I-PLACE", "B-DATE"]
    assert decode_bio_raw(text, char_offsets(text), labels) == [
        ("NAME", 0, 2),
        ("PLACE", 3, 5),
        ("DATE", 6, 7),
    ]
    assert decode_bio(text, char_offsets(text), labels) == [("PERSON", 0, 2)]


def test_decode_bio_matches_legacy_on_mixed_labels():
    rng = random.Random(7)
    choices = ["O"] + [
        f"{tag}-{category}"
        for tag in ("B", "I")
        for category in ("NAME", "ORGANIZATION", "PLACE", "DATE")
    ]
    text = "가나 다라마 바사 아자차카 타파하"
    offsets = char_offsets(text)
    for _ in range(500):
        labels = [rng.choice(choices) for _ in offsets]
        assert decode_bio(text, offsets, labels) == legacy_decode_bio(
            text, offsets, labels
        )


class FakeEncoding:
    def __init__(self, text):
        self.offsets = char_offsets(text)
        self.ids = list(range(len(self.offsets)))
        self.attention_mask = [1] * len(self.ids)
        self.type_ids = [0] * len(self.ids)


class FakeTokenizer:
    def __init__(self):
        self.last = None

    def encode(self, text):
        self.last = text
        return FakeEncoding(text)


class FakeSession:
    """문장 안의 표현에 지정한 라벨을 붙인 logits를 돌려준다."""

    def __init__(self, np, tokenizer, labels, entities):
        self.np = np
        self.tokenizer = tokenizer
        self.index = {label: i for i, label in labels.items()}
        self.entities = entities

    def run(self, _, inputs):
        text = self.tokenizer.last
        offsets = char_offsets(text)
        tags = ["O"] * len(offsets)
        for surface, category in self.entities:
            start = text.find(surface)
            if start < 0:
                continue
            inside = [
                i
                for i, (a, b) in enumerate(offsets)
                if start <= a < start + len(surface)
            ]
            for position, i in enumerate(inside):
                tags[i] = ("B-" if position == 0 else "I-") + category
        logits = self.np.zeros((1, len(offsets), len(self.index)))
        for i, tag in enumerate(tags):
            logits[0, i, self.index[tag]] = 1.0
        return [logits]


def fake_ner(entities, keep_all_labels):
    np = pytest.importorskip("numpy")
    detector = NERDetector.__new__(NERDetector)
    detector.trace = []
    detector.keep_all_labels = keep_all_labels
    detector.discarded_mentions = []
    detector.labels = dict(
        enumerate(
            ["O"]
            + [
                f"{tag}-{category}"
                for category in ("NAME", "ORGANIZATION", "PLACE", "DATE")
                for tag in ("B", "I")
            ]
        )
    )
    detector.tokenizer = FakeTokenizer()
    detector.session = FakeSession(np, detector.tokenizer, detector.labels, entities)
    detector.input_names = {"input_ids", "attention_mask"}
    detector.np = np
    return detector


NER_TEXT = "서진이랑 서울에서 만났다. 번호는 010-0000-1234였다. 어제 부산에 다녀왔다."
NER_ENTITIES = [
    ("서진", "NAME"),
    ("서울", "PLACE"),
    ("부산", "PLACE"),
    ("어제", "DATE"),
]


def spans(mentions):
    return [(m.type, m.start, m.end, m.source, m.raw_label) for m in mentions]


def test_ner_raw_label_and_discarded_mentions():
    detector = fake_ner(NER_ENTITIES, keep_all_labels=True)
    result = detector.detect(NER_TEXT)
    phone = NER_TEXT.index("010")
    name = NER_TEXT.index("서진")
    assert spans(result) == [
        ("PERSON", name, name + 2, "local_ner_model", "NAME"),
        ("PHONE", phone, phone + 13, "rule", None),
    ]
    found = [
        (m.mention_id, m.type, m.start, m.end, m.raw_label)
        for m in detector.discarded_mentions
    ]
    expected = []
    for index, (surface, label) in enumerate(
        [("서울", "PLACE"), ("어제", "DATE"), ("부산", "PLACE")], 1
    ):
        start = NER_TEXT.index(surface)
        expected.append((f"x{index}", "OTHER", start, start + 2, label))
    assert found == expected
    assert all(
        NER_TEXT[m.start : m.end] == m.surface for m in detector.discarded_mentions
    )


def test_ner_keep_all_labels_does_not_change_detect_result():
    with_all = fake_ner(NER_ENTITIES, keep_all_labels=True)
    default = fake_ner(NER_ENTITIES, keep_all_labels=False)
    assert with_all.detect(NER_TEXT) == default.detect(NER_TEXT)
    assert with_all.trace == default.trace
    assert default.discarded_mentions == []


PF_TEXT = "한서진과 서울역에서 3월 2일에 만났다. 번호는 010-0000-1234다."


def pf_entities():
    return [
        entity("private_person", PF_TEXT, "한서진"),
        entity("private_address", PF_TEXT, "서울역"),
        entity("private_date", PF_TEXT, "3월 2일"),
        entity("private_phone", PF_TEXT, "010-0000-1234"),
    ]


def pf_detect(**options):
    detector = PrivacyFilterDetector(FakeBackend(pf_entities()), **options)
    return detector, detector.detect(PF_TEXT)


def test_privacy_filter_raw_label_and_discarded_mentions():
    detector, result = pf_detect(keep_all_labels=True)
    assert [(m.type, m.source, m.raw_label) for m in result] == [
        ("PERSON", "privacy_filter", "private_person"),
        ("PHONE", "rule", None),
    ]
    found = [(m.start, m.end, m.raw_label) for m in detector.discarded_mentions]
    assert found == [
        (*entity("private_address", PF_TEXT, "서울역")[1:], "private_address"),
        (*entity("private_date", PF_TEXT, "3월 2일")[1:], "private_date"),
        (*entity("private_phone", PF_TEXT, "010-0000-1234")[1:], "private_phone"),
    ]
    assert {m.type for m in detector.discarded_mentions} == {"OTHER"}


def test_privacy_filter_keep_all_labels_does_not_change_result():
    with_all, result_all = pf_detect(keep_all_labels=True)
    default, result = pf_detect()
    assert result_all == result
    assert with_all.metadata == default.metadata
    assert default.discarded_mentions == []


def test_privacy_filter_threshold_drops_are_not_discarded_labels():
    detector = PrivacyFilterDetector(
        FakeBackend(pf_entities(), score=0.2), threshold=0.5, keep_all_labels=True
    )
    detector.detect(PF_TEXT)
    # 사람·연락처는 확률 기준으로 버린 것이므로 제외, 대상 밖 라벨만 남는다.
    assert [m.raw_label for m in detector.discarded_mentions] == [
        "private_address",
        "private_date",
    ]


def test_privacy_filter_contact_supplement_keeps_raw_label(monkeypatch):
    # 규칙 탐지의 전화번호 누락을 재현해 Privacy Filter 보완 경로를 탄다.
    monkeypatch.setattr("privmask.privacy_filter.rule_mentions", lambda text: [])
    monkeypatch.setattr("privmask.detection.rule_mentions", lambda text, **kwargs: [])
    detector, result = pf_detect(contacts=True, keep_all_labels=True)
    assert [(m.type, m.raw_label) for m in result] == [
        ("PERSON", "private_person"),
        ("PHONE", "private_phone"),
    ]
    assert "private_phone" not in [m.raw_label for m in detector.discarded_mentions]


class LabeledDetector:
    source = "local_ner_model"
    model = "fake"

    def detect(self, text):
        return [Mention("m1", "PERSON", "한서진", 0, 3, self.source, "NAME")]


def test_prepare_output_has_no_raw_label(tmp_path):
    store = LocalStore(tmp_path / "local.sqlite3")
    try:
        prepared = MaskingEngine(store).prepare(
            "r1", "한서진과 걸었다.", LabeledDetector()
        )
    finally:
        store.close()
    assert set(prepared["mentions"][0]) == {
        "mention_id",
        "type",
        "surface",
        "start",
        "end",
        "source",
        "action",
        "entity_id",
        "basis",
    }
