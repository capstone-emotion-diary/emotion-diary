"""전화·이메일 정규식의 탐지 범위와 안전장치를 합성 예시로 검증한다.

실제 번호·주소는 쓰지 않는다. 기대값은 사람이 정한 정책이다.
"""

import pytest

from privmask.detection import align, model_sentences, rule_mentions
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import PrivacyError

PHONE = "PHONE"
EMAIL = "EMAIL"

# 잡아야 하는 경우: 앞뒤 한글은 구간에 포함되지 않아야 한다.
DETECTED = [
    ("korean_prefix_hyphen", "번호는010-0000-1234", [(PHONE, "010-0000-1234")]),
    ("korean_prefix_and_suffix", "번호는010-0000-1234이야", [(PHONE, "010-0000-1234")]),
    ("korean_prefix_no_hyphen", "번호는01000001234", [(PHONE, "01000001234")]),
    ("korean_prefix_plus82", "번호는+82 10 0000 1234", [(PHONE, "+82 10 0000 1234")]),
    ("colon_prefix", "연락처:010-0000-1234", [(PHONE, "010-0000-1234")]),
    ("korean_suffix_particle", "010-0000-1234로 연락", [(PHONE, "010-0000-1234")]),
    ("korean_suffix_ending", "010-0000-1234이야", [(PHONE, "010-0000-1234")]),
    ("no_hyphen", "번호 01000001234 저장", [(PHONE, "01000001234")]),
    ("space_separated", "번호 010 0000 1234 저장", [(PHONE, "010 0000 1234")]),
    ("plus82_space", "번호 +82 10 0000 1234 저장", [(PHONE, "+82 10 0000 1234")]),
    ("plus82_hyphen", "번호 +82-10-0000-1234 저장", [(PHONE, "+82-10-0000-1234")]),
    ("plus82_compact", "번호 +821000001234 저장", [(PHONE, "+821000001234")]),
    ("parentheses", "(010-0000-1234)", [(PHONE, "010-0000-1234")]),
    ("ascii_quotes", '"010-0000-1234"', [(PHONE, "010-0000-1234")]),
    ("curly_quotes", "“010-0000-1234”", [(PHONE, "010-0000-1234")]),
    ("korean_unit_suffix", "01012345678원", [(PHONE, "01012345678")]),
    (
        "email_korean_prefix_and_suffix",
        "메일은abc@example.com이야",
        [(EMAIL, "abc@example.com")],
    ),
    ("email_korean_suffix", "abc@example.com으로 보내", [(EMAIL, "abc@example.com")]),
    ("email_parentheses", "(abc@example.com)", [(EMAIL, "abc@example.com")]),
    (
        "email_with_digits",
        "user01000001234@example.com",
        [(EMAIL, "user01000001234@example.com")],
    ),
    (
        "email_with_hyphen_phone",
        "a010-0000-1234@example.com",
        [(EMAIL, "a010-0000-1234@example.com")],
    ),
]

# 잡으면 안 되는 경우.
NOT_DETECTED = [
    ("long_digit_run", "0100000123456789"),
    ("digit_prefix", "9010-0000-1234"),
    ("date", "2026-10-27에 만났다"),
    ("amount", "10,000,000원"),
    ("latin_prefix", "tel010-0000-1234"),
    ("underscore_prefix", "id_010-0000-1234"),
    ("identifier_part", "주문번호A01000001234"),
]


def found(text):
    return [(kind, start, end) for kind, start, end, _ in rule_mentions(text)]


def expected_spans(text, items):
    return [(kind, text.index(s), text.index(s) + len(s)) for kind, s in items]


@pytest.mark.parametrize(
    "text, items", [c[1:] for c in DETECTED], ids=[c[0] for c in DETECTED]
)
def test_contact_detected_with_exact_span(text, items):
    assert found(text) == expected_spans(text, items)


@pytest.mark.parametrize(
    "text", [c[1] for c in NOT_DETECTED], ids=[c[0] for c in NOT_DETECTED]
)
def test_not_a_contact(text):
    assert found(text) == []


@pytest.mark.xfail(strict=True, reason="현재 미지원: 점(.) 구분 전화번호")
def test_dot_separated_phone_not_supported_yet():
    text = "010.0000.1234"
    assert found(text) == [(PHONE, 0, len(text))]


@pytest.mark.parametrize(
    "text, items", [c[1:] for c in DETECTED], ids=[c[0] for c in DETECTED]
)
def test_model_view_hides_contacts(text, items):
    # 모델에 넘기는 문장에는 연락처가 공백으로 가려져 남지 않아야 한다.
    view = "".join(s["text"] for s in model_sentences(text))
    for _, surface in items:
        assert surface not in view
    assert len(view) <= len(text)


class NoMentions:
    """모델과 정규식이 모두 놓쳤다고 가정한다. 안전장치만 검증한다."""

    source = "test_no_mentions"

    def detect(self, text):
        return []


class RulesOnly:
    """모델이 아무것도 못 찾았을 때의 기본 경로(align)와 같다."""

    source = "test_rules_only"

    def detect(self, text):
        return align(text, [])


@pytest.fixture
def engine(tmp_path):
    store = LocalStore(str(tmp_path / "local.sqlite3"))
    yield MaskingEngine(store, "test")
    store.close()


def test_finalize_blocks_unmasked_phone_after_korean(engine):
    text = "번호는010-0000-1234 라고 들었다."
    prepared = engine.prepare("req_guard", text, NoMentions())
    assert prepared["status"] == "ready"
    with pytest.raises(PrivacyError) as raised:
        engine.finalize("req_guard")
    assert raised.value.code == "unmasked_contact"


def test_finalize_masks_phone_after_korean(engine):
    text = "번호는010-0000-1234 라고 들었다."
    engine.prepare("req_mask", text, RulesOnly())
    payload = engine.finalize("req_mask")
    assert "010-0000-1234" not in payload["masked_text"]
    assert payload["masked_text"].startswith("번호는[PHONE_")
