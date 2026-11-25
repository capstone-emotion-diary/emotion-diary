import unittest

from privmask.linking import ContextResolver
from privmask.retrieval import CandidateRetriever
from scripts.evaluate_linking import evaluate, summarize


class Encoder:
    identity = "test-only"

    def embed(self, text):
        return [1.0, 0.0]

    embed_query = embed


class Judge:
    identity = "scripted-test-not-accuracy"

    def __init__(self):
        self.calls = 0

    def decide(self, bundle):
        self.calls += 1
        return {
            "decisions": [
                {
                    "mention_id": "m1",
                    "action": "link_existing" if self.calls == 1 else "create_new",
                    "target": "unknown" if self.calls == 1 else "",
                    "evidence": "김민수",
                }
            ]
        }


class EvaluationTest(unittest.TestCase):
    def test_comparisons_receive_identical_opaque_ids_and_candidate_order(self):
        case = {
            "id": "homonym",
            "entities": [
                {"key": key, "type": "PERSON", "canonical": "김민수", "label": key}
                for key in ("수영 코치", "옆집 이웃")
            ],
            "text": "수영 코치 김민수가 왔다",
            "mentions": [{"type": "PERSON", "surface": "김민수"}],
            "expected": ["수영 코치"],
        }
        resolver = ContextResolver(CandidateRetriever(Encoder()), Judge())

        def candidates():
            report = evaluate([case], resolver, include_traces=True)
            return report["cases"][0]["judge_input"]["mentions"][0]["candidates"]

        first = candidates()
        self.assertEqual(len({row["entity_id"] for row in first}), 2)
        self.assertEqual(first, candidates())

    def test_invalid_output_is_reported_and_remaining_cases_still_run(self):
        judge = Judge()
        resolver = ContextResolver(CandidateRetriever(Encoder()), judge)
        case = {
            "entities": [],
            "text": "김민수가 왔다",
            "mentions": [{"type": "PERSON", "surface": "김민수"}],
            "expected": ["new_person"],
        }
        result = evaluate([{**case, "id": "first"}, {**case, "id": "second"}], resolver)
        self.assertEqual(
            (result["total"], result["correct"], result["errors"]), (2, 1, 1)
        )
        self.assertEqual(result["cases"][0]["error"], "link_target_not_in_candidates")
        self.assertIs(resolver.judge, judge)

    def test_case_metrics_separate_wrong_automatic_and_extra_abstentions(self):
        def result(correct, pending, expected_resolved, seconds):
            return {
                "correct": correct,
                "pending": pending,
                "expected_fully_resolved": expected_resolved,
                "elapsed_seconds": seconds,
                "payload": None if pending else {},
            }

        rows = [
            result(True, 0, True, 1),
            result(False, 0, True, 2),
            result(True, 1, False, 3),
            result(False, 1, True, 4),
            {"error": "invalid_link_evidence", "correct": False, "elapsed_seconds": 5},
        ]
        metrics = summarize(rows)
        self.assertEqual(metrics["automatic_cases"], 2)
        self.assertEqual(metrics["incorrect_automatic_cases"], 1)
        self.assertEqual(metrics["held_cases"], 2)
        self.assertEqual(metrics["correct_held_cases"], 1)
        self.assertEqual(metrics["additional_confirmation_cases"], 1)
        self.assertEqual(metrics["automatic_case_rate"], 0.4)
        self.assertEqual(metrics["automatic_case_accuracy"], 0.5)
        self.assertEqual(metrics["latency_seconds_p50"], 3)
        self.assertEqual(metrics["latency_seconds_p95"], 5)
        self.assertIsNone(summarize([])["automatic_case_accuracy"])
        self.assertIsNone(summarize([])["latency_seconds_p50"])
