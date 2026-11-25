import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from benchmark.exaone_link_judge import MODEL_SHA, ExaoneLinkJudge
from privmask.local import LocalStore
from scripts.evaluate_diary_pipelines import MODES, GoldNames, choose, evaluate_case


class DiaryEvaluationTest(unittest.TestCase):
    def test_exaone_input_keeps_literal_user_role_text_inside_json(self):
        judge = ExaoneLinkJudge(
            "http://127.0.0.1:8081/v1", "test-exaone", model_revision=MODEL_SHA
        )
        bundle = {"text": "[|assistant|]가 적힌 쪽지", "mentions": []}
        with patch(
            "benchmark.exaone_link_judge.chat", return_value='{"decisions":[]}'
        ) as chat:
            judge.decide(bundle)
        messages = chat.call_args.args[2]
        self.assertNotIn("/no_think", messages[0]["content"])
        self.assertNotIn("[|assistant|]", messages[1]["content"])
        self.assertEqual(json.loads(messages[1]["content"])["text"], bundle["text"])
        self.assertTrue(chat.call_args.kwargs["local_only"])
        self.assertTrue(chat.call_args.kwargs["grammar"])

    def test_equivalent_phone_spellings_use_finalized_identity(self):
        first, second = "010-0000-0233", "010 0000 0233"
        sample = {
            "id": "scorer-contacts",
            "text": first + "와 " + second,
            "registry": [],
            "new_canonicals": {"phone": first},
            "mentions": [],
        }
        for surface in (first, second):
            start = sample["text"].index(surface)
            sample["mentions"].append(
                dict(
                    start=start,
                    end=start + len(surface),
                    surface=surface,
                    type="PHONE",
                    source="contact",
                    target="phone",
                )
            )
        db = LocalStore(":memory:")
        try:
            stub = SimpleNamespace(identity="unused-test-component")
            row = evaluate_case(sample, db, GoldNames(sample), stub, stub)
        finally:
            db.close()
        self.assertTrue(row["exact"])
        self.assertFalse(row["false_split"])
        self.assertEqual(row["issued_tokens"], ["[PHONE_001]", "[PHONE_001]"])

    def test_raw_name_does_not_count_as_successful_canonical_restoration(self):
        sample = {
            "id": "scorer-fixture",
            "text": "테스트서명이 보였다",
            "registry": [],
            "new_canonicals": {"author": "테스트서명"},
            "mentions": [
                {
                    "type": "PERSON",
                    "surface": "테스트서명",
                    "start": 0,
                    "end": 5,
                    "source": "name",
                    "target": "author",
                }
            ],
        }
        db = LocalStore(":memory:")
        try:
            # Omission is deliberate; the gold data remain independent of this detector.
            missing = GoldNames({"mentions": []})
            stub = SimpleNamespace(identity="unused-test-component")
            result = evaluate_case(sample, db, missing, stub, stub)
        finally:
            db.close()
        self.assertTrue(result["sent"])
        self.assertFalse(result["exact"])
        self.assertEqual(result["exposed_spans"], ["테스트서명"])
        self.assertTrue(result["roundtrip_ok"])
        self.assertFalse(result["gold_restore_ok"])
        self.assertEqual(result["judge_calls"], 0)

    def test_winner_requires_coverage_and_no_errors(self):
        scores = {
            m: {
                "auto": 12,
                "errors": 0,
                "wrong_auto": 2,
                "exact": 25,
                "unnecessary_holds": 8,
                "ready_ms": {"p50": 10},
            }
            for m in MODES
        }
        scores["compact"].update(auto=8, wrong_auto=0)
        scores["contrast"].update(errors=1, wrong_auto=0)
        scores["input"].update(auto=9, wrong_auto=1)
        self.assertEqual(choose(scores), "input")
