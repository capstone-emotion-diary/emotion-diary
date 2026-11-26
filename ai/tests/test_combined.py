"""결합 탐지기: 후처리·병합·전략·NER 창 나누기를 가짜 모델로 검증한다."""

import pytest

from privmask import combined
from privmask.combined import (
    Candidate,
    CombinedDetector,
    load_config,
    merge,
    strip_honorific,
    strip_josa,
)
from privmask.detection import EXT_PHONE, Mention, normalize, rule_mentions
from privmask.local import LocalStore, MaskingEngine
from privmask.ner import NERDetector
from privmask.protocol import PrivacyError

CONFIG = load_config()
RULES = CONFIG["josa"]["rules"]


def cut(text, surface, function, *args):
    start = text.index(surface)
    result = function(text, start, start + len(surface), *args)
    return None if result is None else text[result[0] : result[1]]


@pytest.mark.parametrize(
    ("text", "surface", "expected"),
    [
        ("라온길이랑 걸었다", "라온길이랑", "라온길"),
        ("가나다는 웃었다", "가나다는", "가나다"),
        ("가나다 웃었다", "가나다", "가나다"),
        ("라온이 왔다", "라온이", "라온"),
        ("온이 왔다", "온이", "온이"),  # 한 글자만 남으면 떼지 않는다
        ("마바은 웃었다", "마바은", "마바은"),  # '은'은 3자 이상 남을 때만
        ("마바사은 웃었다", "마바사은", "마바사"),
        ("라온아, 고마워", "라온아", "라온"),
        ("라온아 고마워", "라온아", "라온"),
        ("도라아가 왔다", "도라아가", "도라아"),  # 한 번만 뗀다
        ("라온전자에서 일한다", "라온전자에서", "라온전자"),
    ],
)
def test_strip_josa(text, surface, expected):
    assert cut(text, surface, strip_josa, RULES) == expected


def test_vocative_needs_non_hangul_after():
    text = "누리아가씨"
    assert strip_josa(text, 0, 3, RULES) == (0, 3)


@pytest.mark.parametrize(
    ("text", "surface", "expected"),
    [
        ("가나다 선생님", "가나다 선생님", "가나다"),
        ("가대리가 왔다", "가대리", "가"),
        ("가나다 과장님", "가나다 과장님", "가나다"),
        ("팀장님이 왔다", "팀장님", None),
        ("준형이 왔다", "준형", "준형"),  # 붙여 쓴 한 글자 호칭은 이름일 수 있다
        ("가나 형", "가나 형", "가나"),
        ("님 가나다", "님 가나다", "가나다"),
    ],
)
def test_strip_honorific(text, surface, expected):
    assert cut(text, surface, strip_honorific, CONFIG["honorific"]) == expected


def candidate(text, surface, kind, source="ner", contact=False, occurrence=1):
    start = -1
    for _ in range(occurrence):
        start = text.index(surface, start + 1)
    return Candidate(kind, start, start + len(surface), {source}, {source}, contact)


PRIORITY = CONFIG["priority"]["order"]


def spans(text, items):
    return [(c.type, text[c.start : c.end]) for c in items]


def test_merge_same_type_excludes_particle_another_model_left_out():
    text = "가나다랑 걸었다"
    items = [
        candidate(text, "가나다랑", "PERSON"),
        candidate(text, "가나다", "PERSON", "pf"),
    ]
    events = []
    merged = merge(text, items, PRIORITY, RULES, False, events)
    assert spans(text, merged) == [("PERSON", "가나다")]
    assert merged[0].sources == {"ner", "pf"}
    assert events[0]["event"] == "merged"


def test_merge_different_types_uses_priority_and_union():
    text = "라온전자 가나다 왔다"
    items = [
        candidate(text, "라온전자 가나", "ORGANIZATION"),
        candidate(text, "가나다", "PERSON", "pf"),
    ]
    merged = merge(text, items, PRIORITY, RULES, False, [])
    assert spans(text, merged) == [("PERSON", "라온전자 가나다")]


def test_merge_keeps_contact_exact_and_drops_overlapping_names():
    text = "번호 010-0000-1111 가나"
    items = [
        candidate(text, "010-0000-1111", "PHONE", "regex", contact=True),
        candidate(text, "1111 가나", "PERSON"),
        candidate(text, "가나", "PERSON", "pf"),
    ]
    events = []
    merged = merge(text, items, PRIORITY, RULES, True, events)
    assert spans(text, merged) == [("PHONE", "010-0000-1111"), ("PERSON", "가나")]
    assert any(e["event"] == "inside_contact_dropped" for e in events)


class FakeNER:
    model = "fake-ner"
    identity = "n"

    def __init__(self, spans):
        self.spans = spans
        self.windows = []

    def raw_spans(self, text, window=None):
        self.windows.append(window)
        return list(self.spans)


class FakePF:
    model = "fake-pf"
    identity = "p"

    def __init__(self, spans):
        self.spans = spans
        self.calls = 0

    def _spans(self, text):
        self.calls += 1
        return list(self.spans)


TEXT = "가나다랑 라온전자에서 마바사 선생님을 만났다. 02-0000-1111, 010-0000-2222, 000-0000-0000-11"


def at(surface, occurrence=1):
    start = -1
    for _ in range(occurrence):
        start = TEXT.index(surface, start + 1)
    return start, start + len(surface)


def fakes():
    ner = FakeNER(
        [
            ("NAME", *at("가나다랑")),
            ("ORGANIZATION", *at("라온전자")),
            ("PLACE", *at("라온전자에서")[0:1], at("라온전자에서")[1]),
        ]
    )
    # PLACE는 ORGANIZATION과 같은 위치지만 참고 라벨이라 마스킹에 쓰지 않는다.
    pf = FakePF(
        [
            ("private_person", *at("가나다"), 0.9),
            ("private_person", *at("마바사 선생님"), 0.8),
            ("private_person", *at("만났다"), 0.2),  # threshold 미만
            ("account_number", *at("02-0000-1111"), 0.9),
        ]
    )
    return ner, pf


def detect(strategy, post=False, **options):
    ner, pf = fakes()
    detector = CombinedDetector(
        ner,
        pf,
        strategy=strategy,
        strip_josa=post,
        strip_honorific=post,
        keep_all_labels=True,
        **options,
    )
    return detector, [(m.type, m.surface, m.source) for m in detector.detect(TEXT)]


def test_union_without_postprocess():
    detector, found = detect("union")
    assert found == [
        ("PERSON", "가나다", "combined"),
        ("ORGANIZATION", "라온전자", "combined"),
        ("PERSON", "마바사 선생님", "combined"),
        ("PHONE", "010-0000-2222", "rule"),
    ]
    assert detector.metadata["pf_below_threshold"] == 1
    labels = {m.raw_label for m in detector.discarded_mentions}
    assert labels == {"PLACE", "account_number"}


def test_union_with_postprocess_strips_title():
    _, found = detect("union", post=True)
    assert ("PERSON", "마바사", "combined") in found


def test_intersection_keeps_only_people_both_models_found():
    _, found = detect("intersection")
    people = [s for t, s, _ in found if t == "PERSON"]
    assert people == ["가나다"]
    assert ("ORGANIZATION", "라온전자", "combined") in found


def test_category_routing_uses_configured_sources_only():
    ner, pf = fakes()
    detector = CombinedDetector(ner, None, strategy="category_routing")
    assert detector.uses() == {"ner"}
    found = [(m.type, m.surface) for m in detector.detect(TEXT)]
    assert found == [
        ("PERSON", "가나다랑"),
        ("ORGANIZATION", "라온전자"),
        ("PHONE", "010-0000-2222"),
    ]
    assert pf.calls == 0


def test_union_ext_regex_masks_area_code_phone_and_reports_account_only():
    detector, found = detect("union_ext_regex")
    assert ("PHONE", "02-0000-1111", "combined") in found
    assert all(t in ("PERSON", "ORGANIZATION", "PHONE", "EMAIL") for t, _, _ in found)
    reference = {(m.raw_label, m.surface) for m in detector.discarded_mentions}
    assert ("regex_account", "000-0000-0000-11") in reference


def test_missing_model_and_bad_strategy_rejected():
    ner, _ = fakes()
    with pytest.raises(PrivacyError) as caught:
        CombinedDetector(ner, None, strategy="union")
    assert caught.value.code == "combined_model_missing"
    with pytest.raises(PrivacyError) as caught:
        CombinedDetector(ner, None, strategy="vote")
    assert caught.value.code == "invalid_combined_strategy"


def test_pf_contact_supplement_needs_supported_format():
    text = "연락은 010.0000.3333로"
    start = text.index("010")
    pf = FakePF([("private_phone", start, start + 13, 0.9)])
    plain = CombinedDetector(FakeNER([]), pf, strategy="union")
    with pytest.raises(PrivacyError) as caught:
        plain.detect(text)
    assert caught.value.code == "privacy_filter_unsupported_contact"
    ext = CombinedDetector(FakeNER([]), pf, strategy="union_ext_regex")
    assert [(m.type, m.surface) for m in ext.detect(text)] == [
        ("PHONE", "010.0000.3333")
    ]


def test_ner_window_option_is_passed():
    ner, pf = fakes()
    CombinedDetector(ner, pf, ner_window=True).detect(TEXT)
    CombinedDetector(ner, pf, ner_window=False).detect(TEXT)
    assert ner.windows == [True, False]


def test_extended_phone_is_only_used_by_combined():
    assert EXT_PHONE.fullmatch("02-0000-1111")
    assert rule_mentions("02-0000-1111 010.0000.1111") == []
    assert normalize("PHONE", "010.0000.1111") == normalize("PHONE", "010-0000-1111")
    assert normalize("PHONE", "02 - 0000 - 1111") == "0200001111"


class ListDetector:
    source = "combined"
    model = "fake"

    def __init__(self, mentions):
        self.mentions = mentions

    def detect(self, text):
        return self.mentions


def test_ext_phone_mention_finalizes(tmp_path):
    text = "번호는 02-0000-1111이야"
    start = text.index("02")
    mention = Mention("m1", "PHONE", "02-0000-1111", start, start + 12, "combined")
    store = LocalStore(tmp_path / "local.sqlite3")
    try:
        engine = MaskingEngine(store)
        prepared = engine.prepare("r1", text, ListDetector([mention]))
        assert prepared["status"] == "ready"
        payload = engine.finalize("r1")
    finally:
        store.close()
    assert payload["masked_text"] == "번호는 [PHONE_001]이야"


def test_build_detector_combined_passes_options(monkeypatch):
    from privmask.detectors import build_detector

    calls = []

    def fake(cls, ner_directory, pf_directory, quantized, **options):
        calls.append((ner_directory, pf_directory, quantized, options))
        return "detector"

    monkeypatch.setattr(CombinedDetector, "from_dirs", classmethod(fake))
    result = build_detector(
        "combined",
        ner_directory="n",
        pf_directory="p",
        combination="intersection",
        strip_josa=False,
        keep_all_labels=True,
    )
    assert result == "detector"
    ner_dir, pf_dir, quantized, options = calls[0]
    assert (ner_dir, pf_dir, quantized) == ("n", "p", False)
    assert options["strategy"] == "intersection"
    assert options["strip_josa"] is False
    assert options["keep_all_labels"] is True


def test_config_lists_are_general_grammar_only():
    # 설정 파일의 조사·호칭은 짧은 일반어만 있어야 한다(이름·기관 문자열 금지).
    words = [w for rule in RULES for w in rule["suffixes"]]
    words += CONFIG["honorific"]["titles"] + CONFIG["honorific"]["spaced_only"]
    assert all(1 <= len(w) <= 4 for w in words)
    assert combined.STRATEGIES == (
        "union",
        "intersection",
        "category_routing",
        "union_ext_regex",
        "category_routing_ext_regex",
    )


# ---------------------------------------------------------------- NER 창 나누기


class WindowEncoding:
    def __init__(self, text, special):
        chars = [(i, c) for i, c in enumerate(text) if not c.isspace()]
        self.ids = [10 + i for i, _ in chars]
        self.offsets = [(i, i + 1) for i, _ in chars]
        if special:
            self.ids = [2, *self.ids, 3]
            self.offsets = [(0, 0), *self.offsets, (0, 0)]
        self.attention_mask = [1] * len(self.ids)
        self.type_ids = [0] * len(self.ids)


class WindowTokenizer:
    def encode(self, text, add_special_tokens=True):
        return WindowEncoding(text, add_special_tokens)

    def token_to_id(self, token):
        return {"[CLS]": 2, "[SEP]": 3}.get(token)


class WindowSession:
    """토큰 id에서 글자 위치를 알아내 지정한 구간에 BIO 라벨을 붙인다."""

    def __init__(self, np, entity):
        self.np = np
        self.entity = entity
        self.lengths = []

    def run(self, _, inputs):
        ids = inputs["input_ids"][0]
        self.lengths.append(len(ids))
        logits = self.np.zeros((1, len(ids), 3))
        start, end = self.entity
        for index, token in enumerate(ids):
            position = int(token) - 10
            label = 0
            if start <= position < end:
                label = 1 if position == start or index == 1 else 2
            logits[0, index, label] = 1.0
        return [logits]


def window_ner(entity, window):
    np = pytest.importorskip("numpy")
    detector = NERDetector.__new__(NERDetector)
    detector.trace = []
    detector.keep_all_labels = False
    detector.discarded_mentions = []
    detector.window = window
    detector.labels = {0: "O", 1: "B-NAME", 2: "I-NAME"}
    detector.tokenizer = WindowTokenizer()
    detector.session = WindowSession(np, entity)
    detector.input_names = {"input_ids", "attention_mask"}
    detector.np = np
    return detector


def test_ner_window_splits_long_sentence_and_merges_boundary_span():
    text = "가" * 700
    entity = (508, 512)  # 첫 창(510토큰) 경계에 걸친다
    detector = window_ner(entity, window=True)
    assert detector.raw_spans(text) == [("NAME", 508, 512)]
    assert max(detector.session.lengths) == 512
    assert len(detector.session.lengths) == 2


def test_ner_without_window_still_stops_on_long_sentence():
    detector = window_ner((0, 2), window=False)
    with pytest.raises(PrivacyError) as caught:
        detector.detect("가" * 600)
    assert caught.value.code == "ner_input_too_long"
    # 결합 탐지기는 같은 모델 객체에서 창 나누기만 켤 수 있다.
    assert detector.raw_spans("가" * 600, window=True) == [("NAME", 0, 2)]


def test_category_routing_ext_regex_uses_ner_and_extended_phone_without_pf():
    ner, pf = fakes()
    detector = CombinedDetector(
        ner, None, strategy="category_routing_ext_regex", keep_all_labels=True
    )
    assert detector.uses() == {"ner"}
    found = [(m.type, m.surface) for m in detector.detect(TEXT)]
    assert ("PHONE", "02-0000-1111") in found
    assert ("PERSON", "마바사") not in found  # PF 후보는 쓰지 않는다
    assert pf.calls == 0
    reference = {m.raw_label for m in detector.discarded_mentions}
    assert "regex_account" in reference  # 계좌는 마스킹하지 않고 참고로만


def test_default_preserves_true_name_final_syllables():
    text = "오늘 김민아 선생님과 담당자 김태이를 만났다."
    names = ["김민아", "김태이"]
    spans = [("NAME", text.index(n), text.index(n) + len(n)) for n in names]
    detector = CombinedDetector(ner=FakeNER(spans))
    assert [m.surface for m in detector.detect(text)] == names
