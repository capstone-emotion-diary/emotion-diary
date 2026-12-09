"""Mention.from_dict와 --link-context 경로의 prepare → finalize 왕복 회귀 테스트."""

import json

import pytest
from test_context_linking import DeterministicEncoder, ScriptedJudge, decision

from privmask import cli
from privmask.detection import Mention
from privmask.linking import ContextResolver
from privmask.local import LocalStore, MaskingEngine
from privmask.ner import explicit_mentions
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever

BASE = {
    "mention_id": "m1",
    "type": "PERSON",
    "surface": "가나다",
    "start": 0,
    "end": 3,
    "source": "local_ner_model",
}


def test_from_dict_fills_missing_optional_field_with_default():
    original = Mention(**BASE, raw_label="NAME")
    restored = Mention.from_dict(original.to_dict())
    assert restored.raw_label is None
    assert restored.to_dict() == original.to_dict()


def test_from_dict_keeps_optional_field_when_present():
    assert Mention.from_dict({**BASE, "raw_label": "NAME"}).raw_label == "NAME"


def test_from_dict_ignores_unknown_keys():
    # prepare·finalize 계획 dict에는 Mention 밖의 키가 함께 들어 있다.
    plan = {**BASE, "action": "create_new", "token": "[PERSON_001]", "basis": "x"}
    assert Mention.from_dict(plan) == Mention(**BASE)


@pytest.mark.parametrize("missing", ["mention_id", "type", "start", "source"])
def test_from_dict_rejects_missing_required_field(missing):
    value = {k: v for k, v in BASE.items() if k != missing}
    with pytest.raises(PrivacyError) as caught:
        Mention.from_dict(value)
    assert caught.value.code == "invalid_mention"


def test_from_dict_rejects_non_dict():
    with pytest.raises(PrivacyError):
        Mention.from_dict([("mention_id", "m1")])


TEXT = "가나다랑 산책했고 걔가 먼저 웃었다"


class LabeledDetector:
    """raw_label이 붙는 NER 경로처럼 Mention을 돌려준다(모델 없음)."""

    source = "local_ner_model"
    model = "fake"

    def detect(self, text):
        start = text.index("가나다")
        reference = text.index("걔")
        mentions = explicit_mentions(
            text, [("PERSON", start, start + 3), ("PERSON", reference, reference + 1)]
        )
        assert mentions[0].raw_label == "NAME"
        return mentions


def resolver():
    return ContextResolver(
        CandidateRetriever(DeterministicEncoder(), 5),
        ScriptedJudge(
            [
                decision("m1", "create_new", evidence="가나다"),
                decision("m2", "link_mention", "m1", evidence="걔"),
            ]
        ),
    )


def test_link_context_prepare_finalize_roundtrip(tmp_path):
    store = LocalStore(tmp_path / "local.sqlite3")
    try:
        engine = MaskingEngine(store, "alice")
        prepared = engine.prepare("r1", TEXT, LabeledDetector(), resolver=resolver())
        assert prepared["pending"] == []
        assert all("raw_label" not in m for m in prepared["mentions"])
        wire = engine.finalize("r1")
        token = store.list_entities("alice")[0]["token"]
        assert wire["masked_text"].count(token) == 2
        assert engine.roundtrip("r1") == TEXT
        count = store.db.execute("SELECT count(*) FROM link_observations")
        assert count.fetchone()[0] == 2
    finally:
        store.close()


def test_cli_link_context_prepare_finalize_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "context_resolver", lambda args: resolver())
    monkeypatch.setattr(cli, "build_detector", lambda *a, **k: LabeledDetector())
    source = tmp_path / "input.json"
    source.write_text(
        json.dumps({"request_id": "r1", "text": TEXT}, ensure_ascii=False),
        encoding="utf-8",
    )
    db = str(tmp_path / "local.sqlite3")
    prepared, final = tmp_path / "prepared.json", tmp_path / "final.json"
    common = ["--db", db, "--scope", "alice"]
    assert (
        cli.main(
            [
                *common,
                "prepare",
                "--input",
                str(source),
                "--ner-dir",
                "unused",
                "--link-context",
                "--out",
                str(prepared),
            ]
        )
        == 0
    )
    assert json.loads(prepared.read_text(encoding="utf-8"))["status"] == "ready"
    assert (
        cli.main([*common, "finalize", "--request-id", "r1", "--out", str(final)]) == 0
    )
    masked = json.loads(final.read_text(encoding="utf-8"))["masked_text"]
    assert "가나다" not in masked and "걔" not in masked
