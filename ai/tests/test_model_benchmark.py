import unittest
from unittest.mock import patch

from privmask.protocol import PrivacyError
from scripts.benchmark_local_models import TimedJudge, timing_summary


class ModelBenchmarkTest(unittest.TestCase):
    def test_timing_percentiles_and_empty_samples(self):
        result = timing_summary([40, 10, 20, 30])
        self.assertEqual(
            (result["count"], result["p50_ms"], result["p95_ms"]), (4, 25, 40)
        )
        self.assertIsNone(timing_summary([])["p95_ms"])

    def test_benchmark_disables_prompt_reuse_and_refuses_truncated_outputs(self):
        bundle = {
            "text": "김민수가 왔다",
            "mentions": [
                {
                    "mention_id": "m1",
                    "type": "PERSON",
                    "surface": "김민수",
                    "start": 0,
                    "end": 3,
                    "candidates": [],
                    "alias_overflow": False,
                }
            ],
        }
        response = {
            "choices": [
                {"finish_reason": "stop", "message": {"content": '{"decisions":[]}'}}
            ],
            "usage": {"completion_tokens": 7},
            "timings": {"predicted_per_second": 30},
        }
        judge = TimedJudge(model_revision="test-only", wire_format="legacy")
        with patch(
            "scripts.benchmark_local_models.post_json", return_value=response
        ) as call:
            judge.decide(bundle)
            body = call.call_args.args[1]
            self.assertIs(body["cache_prompt"], False)
            self.assertIs(body["chat_template_kwargs"]["enable_thinking"], False)
            self.assertTrue(body["grammar"].startswith("root ::="))
            self.assertEqual(call.call_args.kwargs["timeout"], 300)
            self.assertEqual(judge.last_metrics["usage"]["completion_tokens"], 7)
            response["choices"][0]["finish_reason"] = "length"
            with self.assertRaisesRegex(PrivacyError, "model_output_truncated"):
                judge.decide(bundle)
