import unittest

from privmask.linking import ContextResolver
from privmask.retrieval import CandidateRetriever
from scripts.evaluate_linking import evaluate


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
