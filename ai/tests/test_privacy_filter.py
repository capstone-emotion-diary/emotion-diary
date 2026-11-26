"""모델 없이 가짜 토큰 분류 출력으로 Privacy Filter 경로를 검증한다."""

import pytest

from privmask.detection import rule_mentions
from privmask.privacy_filter import (
    PrivacyFilterDetector,
    decode_bioes,
    merge,
    windows,
)
from privmask.protocol import PrivacyError


class FakeBackend:
    """글자 하나를 토큰 하나로 보고, 지정한 원문 구간에 BIOES 라벨을 붙인다."""

    model_id = "fake/privacy-filter@test"
    weights_sha256 = "0" * 64

    def __init__(self, entities=(), max_tokens=10_000, score=0.99, fail=None):
        self.entities = list(entities)
        self.max_tokens = max_tokens
        self.score = score
        self.fail = fail
        self.calls = []
        self.text = ""

    def encode(self, text):
        if self.fail == "encode":
            raise RuntimeError("boom")
        self.text = text
        return list(range(len(text))), [(i, i + 1) for i in range(len(text))]

    def predict(self, ids):
        if self.fail == "predict":
            raise RuntimeError("boom")
        self.calls.append((ids[0], ids[-1] + 1))
        labels = []
        for index in ids:
            label = "O"
            for category, start, end in self.entities:
                if start <= index < end:
                    if end - start == 1:
                        tag = "S"
                    elif index == start:
                        tag = "B"
                    elif index == end - 1:
                        tag = "E"
                    else:
                        tag = "I"
                    label = f"{tag}-{category}"
            labels.append(label)
        return labels, [self.score] * len(ids)


def span(text, surface, occurrence=1):
    start = -1
    for _ in range(occurrence):
        start = text.index(surface, start + 1)
    return start, start + len(surface)


def entity(category, text, surface, occurrence=1):
    return (category, *span(text, surface, occurrence))


def detect(text, entities, **options):
    detector = PrivacyFilterDetector(FakeBackend(entities), **options)
    return detector, detector.detect(text)


def test_decode_bioes_groups_tags_and_keeps_minimum_score():
    offsets = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)]
    labels = [
        "B-private_person",
        "I-private_person",
        "E-private_person",
        "O",
        "S-private_email",
    ]
    scores = [0.9, 0.5, 0.8, 0.99, 0.7]
    assert decode_bioes(offsets, labels, scores) == [
        ("private_person", 0, 3, 0.5),
        ("private_email", 4, 5, 0.7),
    ]


def test_decode_bioes_ignores_orphan_inside_and_end_tags():
    offsets = [(i, i + 1) for i in range(6)]
    labels = [
        "I-private_person",
        "B-private_person",
        "E-private_person",
        "I-private_person",
        "E-private_person",
        "O",
    ]
    invalid = [0]
    spans = decode_bioes(offsets, labels, [1.0] * 6, invalid)
    assert spans == [("private_person", 1, 3, 1.0)]
    assert invalid == [3]


def test_decode_bioes_rejects_length_mismatch():
    with pytest.raises(PrivacyError) as raised:
        decode_bioes([(0, 1)], ["O", "O"], [1.0])
    assert raised.value.code == "invalid_privacy_filter_output"


def test_person_maps_to_person_with_source_offsets_and_particle_kept():
    text = "오늘 한서진이랑 밥을 먹었다."
    # 모델이 조사 '이랑'까지 잡아도 잘라내지 않는다.
    detector, mentions = detect(text, [entity("private_person", text, "한서진이랑")])
    assert [(m.type, m.start, m.end, m.source) for m in mentions] == [
        ("PERSON", *span(text, "한서진이랑"), "privacy_filter")
    ]
    assert mentions[0].surface == "한서진이랑"
    assert mentions[0].mention_id == "m1"


def test_non_target_labels_are_discarded_and_counted():
    text = "윤다온은 서울시 어딘가 1번지에 산다. 사이트는 example.org 이다."
    entities = [
        entity("private_person", text, "윤다온"),
        entity("private_address", text, "서울시 어딘가 1번지"),
        entity("private_url", text, "example.org"),
    ]
    detector, mentions = detect(text, entities)
    assert [m.type for m in mentions] == ["PERSON"]
    assert detector.metadata["discarded_labels"] == {
        "private_address": 1,
        "private_url": 1,
    }


def test_contacts_are_discarded_by_default_and_rule_still_masks():
    text = "연락처는 010-1234-5678 이다."
    detector, mentions = detect(text, [entity("private_phone", text, "010-1234-5678")])
    assert [(m.type, m.source) for m in mentions] == [("PHONE", "rule")]
    assert detector.metadata["discarded_labels"] == {"private_phone": 1}


def test_contacts_option_preserves_regex_matches():
    # 한글 뒤 번호도 정규식이 탐지하므로 모델의 같은 연락처를 중복 추가하지 않는다.
    text = "번호는010-1234-5678 이고 메일은 a@b.com 이다."
    entities = [
        entity("private_phone", text, "010-1234-5678"),
        entity("private_email", text, "a@b.com"),
    ]
    backend = FakeBackend(entities)
    detector = PrivacyFilterDetector(backend, contacts=True)
    mentions = detector.detect(text)
    assert [(m.type, m.source) for m in mentions] == [
        ("PHONE", "rule"),
        ("EMAIL", "rule"),
    ]
    assert detector.metadata["contacts_added"] == 0


def test_unsupported_contact_format_stops_without_raw_text():
    text = "집 전화는 02-123-4567 이다."
    backend = FakeBackend([entity("private_phone", text, "02-123-4567")])
    detector = PrivacyFilterDetector(backend, contacts=True)
    with pytest.raises(PrivacyError) as raised:
        detector.detect(text)
    assert raised.value.code == "privacy_filter_unsupported_contact"
    assert "02-123" not in str(raised.value.details())
    assert "02-123" not in str(detector.trace)


def test_threshold_drops_low_score_spans():
    text = "강하린을 만났다."
    backend = FakeBackend([entity("private_person", text, "강하린")], score=0.4)
    detector = PrivacyFilterDetector(backend, threshold=0.5)
    assert detector.detect(text) == []
    assert detector.metadata["below_threshold"] == 1


def test_invalid_threshold_rejected():
    with pytest.raises(PrivacyError):
        PrivacyFilterDetector(FakeBackend(), threshold=1.5)


def test_long_input_is_split_and_boundary_duplicates_merged():
    text = "가" * 30 + " 서다인 " + "나" * 30
    target = entity("private_person", text, "서다인")
    backend = FakeBackend([target])
    detector = PrivacyFilterDetector(backend, max_tokens=16)
    mentions = detector.detect(text)
    assert len(backend.calls) > 1
    assert backend.calls[-1][1] == len(text)
    assert [(m.start, m.end) for m in mentions] == [target[1:]]


def test_windows_cover_whole_input_with_overlap():
    result = windows(50, 16)
    assert result[0][0] == 0 and result[-1][1] == 50
    for (_, end), (start, _) in zip(result, result[1:]):
        assert start < end


def test_merge_joins_same_kind_overlaps_only():
    spans = [
        ("private_person", 0, 3, 0.9),
        ("private_person", 2, 5, 0.6),
        ("private_email", 2, 4, 0.9),
    ]
    assert merge(spans) == [
        ("private_person", 0, 5, 0.6),
        ("private_email", 2, 4, 0.9),
    ]


def test_repeated_name_missed_by_model_fails_alignment():
    text = "정우진과 정우진의 동생."
    with pytest.raises(PrivacyError) as raised:
        detect(text, [entity("private_person", text, "정우진")])
    assert raised.value.code == "unreviewed_repeated_surface"


@pytest.mark.parametrize("stage", ["encode", "predict"])
def test_backend_failure_raises_instead_of_passing_text(stage):
    backend = FakeBackend(fail=stage)
    detector = PrivacyFilterDetector(backend)
    with pytest.raises(PrivacyError) as raised:
        detector.detect("문장이다.")
    assert raised.value.stage == "detection"


def test_missing_model_dir_raises():
    with pytest.raises(PrivacyError) as raised:
        PrivacyFilterDetector.from_dir("does-not-exist")
    assert raised.value.code == "invalid_privacy_filter_files"


def test_contacts_option_adds_only_what_regex_missed(monkeypatch):
    # 연락처 형식 검증은 유지하고, 규칙 탐지의 전화번호 누락만 재현한다.
    def missing_phone(text, **kwargs):
        return [
            mention
            for mention in rule_mentions(text, **kwargs)
            if mention[0] != "PHONE"
        ]

    monkeypatch.setattr("privmask.privacy_filter.rule_mentions", missing_phone)
    monkeypatch.setattr("privmask.detection.rule_mentions", missing_phone)
    text = "번호는010-1234-5678 이고 메일은 a@b.com 이다."
    backend = FakeBackend(
        [
            entity("private_phone", text, "010-1234-5678"),
            entity("private_email", text, "a@b.com"),
        ]
    )
    detector = PrivacyFilterDetector(backend, contacts=True)
    mentions = detector.detect(text)
    assert [(m.type, m.surface, m.start, m.end, m.source) for m in mentions] == [
        ("PHONE", "010-1234-5678", *span(text, "010-1234-5678"), "privacy_filter"),
        ("EMAIL", "a@b.com", *span(text, "a@b.com"), "rule"),
    ]
    assert detector.metadata["contacts_added"] == 1
