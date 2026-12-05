import sqlite3
import tempfile
import unittest
from pathlib import Path

from privmask.linking import ContextResolver
from privmask.local import LocalStore, MaskingEngine
from privmask.retrieval import CandidateRetriever
from scripts.evaluate_linking import AnnotatedDetector
from scripts.model_profile import Trace, breakdown, profile_request


class Encoder:
    identity = "scripted-test-only"

    class Tokenizer:
        def encode(self, text):
            return [1, 2]

    class Session:
        def run(self, *args):
            return [1.0, 0.0]

    def __init__(self):
        self.tokenizer, self.session = self.Tokenizer(), self.Session()

    def _vector(self, ids):
        return self.session.run(ids)

    def embed(self, text):
        return self._vector(self.tokenizer.encode(text))

    embed_query = embed


class Judge:
    identity = "scripted-test-not-performance"
    last_metrics = {}

    def decide(self, bundle):
        return {
            "decisions": [
                {
                    "mention_id": mention["mention_id"],
                    "action": "link_existing",
                    "target": mention["candidates"][0]["entity_id"],
                    "evidence": mention["surface"],
                }
                for mention in bundle["mentions"]
            ]
        }


class ModelProfileTest(unittest.TestCase):
    def test_nested_spans_and_engine_partition_do_not_double_count(self):
        clock = [0.0]
        trace = Trace(lambda: clock[0])
        with trace.span("pipeline_python_other"):
            clock[0] += 0.01
            with trace.span("qwen_http"):
                clock[0] += 0.08
            clock[0] += 0.01
        result = breakdown(trace.events, {"prompt_ms": 50, "predicted_ms": 20})
        values = {r["name"]: r["milliseconds"] for r in result["components"]}
        self.assertAlmostEqual(result["total_ms"], 100)
        self.assertAlmostEqual(values["qwen_http_and_server_other"], 10)
        self.assertAlmostEqual(sum(values.values()), 100)
        self.assertAlmostEqual(
            sum(r["share_percent"] for r in result["components"]), 100
        )
        self.assertTrue(result["engine_partitioned"])
        invalid = breakdown(trace.events, {"prompt_ms": 90, "predicted_ms": 20})
        self.assertFalse(invalid["engine_partitioned"])
        self.assertNotIn("qwen_prefill", {r["name"] for r in invalid["components"]})
        self.assertAlmostEqual(invalid["accounting_error_ms"], 0)

    def test_real_sqlite_finalize_restore_and_instrumentation_cleanup(self):
        encoder, judge = Encoder(), Judge()
        tokenizer = encoder.tokenizer
        retriever = CandidateRetriever(encoder)
        resolver = ContextResolver(retriever, judge)
        with tempfile.TemporaryDirectory() as temporary:
            store = LocalStore(str(Path(temporary) / "profile.sqlite3"))
            try:
                store.register("benchmark", "PERSON", "김민수", "회사 동료")
                engine = MaskingEngine(store, "benchmark")
                detector = AnnotatedDetector([{"type": "PERSON", "surface": "김민수"}])
                result = profile_request(
                    store,
                    encoder,
                    retriever,
                    resolver,
                    judge,
                    engine,
                    detector,
                    "회사 동료 김민수가 왔다",
                    "profile-test",
                )
                self.assertTrue(result["finalized"])
                self.assertEqual(result["pending_mentions"], 0)
                names = {r["name"] for r in result["components"]}
                self.assertTrue(
                    {
                        "e5_onnx",
                        "e5_tokenize",
                        "sqlite_commit",
                        "decision_validation",
                        "response_restore_python",
                    }
                    <= names
                )
                self.assertAlmostEqual(result["accounting_error_ms"], 0, places=7)
                self.assertIsInstance(store.db, sqlite3.Connection)
                self.assertIs(encoder.tokenizer, tokenizer)
                self.assertNotIn("trace", vars(judge))
                self.assertNotIn("_validate", vars(resolver))
                self.assertEqual(
                    engine.roundtrip("profile-test"), "회사 동료 김민수가 왔다"
                )
            finally:
                store.close()

    def test_unresolved_organization_is_blocked_and_restore_is_not_reported_as_zero(
        self,
    ):
        class Unresolved(Judge):
            def decide(self, bundle):
                return {
                    "decisions": [
                        {
                            "mention_id": "m1",
                            "action": "unresolved",
                            "target": "",
                            "evidence": "",
                        }
                    ]
                }

        encoder, judge = Encoder(), Unresolved()
        retriever = CandidateRetriever(encoder)
        resolver = ContextResolver(retriever, judge)
        with tempfile.TemporaryDirectory() as temporary:
            store = LocalStore(str(Path(temporary) / "blocked.sqlite3"))
            try:
                store.register("benchmark", "ORGANIZATION", "새빛재단", "재단")
                result = profile_request(
                    store,
                    encoder,
                    retriever,
                    resolver,
                    judge,
                    MaskingEngine(store, "benchmark"),
                    AnnotatedDetector(
                        [{"type": "ORGANIZATION", "surface": "새빛재단"}]
                    ),
                    "새빛재단에 갔다",
                    "blocked",
                )
                self.assertFalse(result["finalized"])
                self.assertEqual(result["blocked"], "confirmation_required")
                self.assertNotIn(
                    "response_restore_python",
                    {row["name"] for row in result["components"]},
                )
                self.assertEqual(store.revision("benchmark"), 2)
                self.assertNotIn("trace", vars(judge))
            finally:
                store.close()
