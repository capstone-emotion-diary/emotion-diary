import argparse
import unittest
from unittest.mock import patch

from privmask.collision_review import CollisionReviewResolver
from privmask.detection import Mention
from privmask.link_options import add_link_options, context_resolver
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever
from scripts.evaluate_diary_pipelines import GoldNames, evaluate_case


class Encoder:
    identity = "scorer-test-encoder"

    def embed(self, text):
        return [1.0, 0.0]

    embed_query = embed


class Judge:
    identity = "scorer-test-judge"

    def __init__(self):
        self.calls = 0

    def decide(self, bundle):
        self.calls += 1
        result = []
        for m in bundle["mentions"]:
            if m["surface"] == "그분":
                action, target = "link_mention", "m1"
            else:
                action, target = (
                    "link_existing",
                    next(c["entity_id"] for c in m["candidates"] if c["alias_match"]),
                )
            result.append(
                dict(
                    mention_id=m["mention_id"],
                    action=action,
                    target=target,
                    evidence=m["surface"],
                )
            )
        return {"decisions": result}


class CollisionReviewTest(unittest.TestCase):
    def setUp(self):
        self.store = LocalStore(":memory:")
        self.addCleanup(self.store.close)
        self.engine = MaskingEngine(self.store, "scope")
        self.judge = Judge()
        self.resolver = CollisionReviewResolver(
            CandidateRetriever(Encoder()), self.judge
        )
        self.early = CollisionReviewResolver(
            self.resolver.retriever, self.judge, early_collision_review=True
        )

    def prepare(
        self, text, surfaces, *, kind="PERSON", resolver=None, request_id="request"
    ):
        detector = GoldNames(
            {
                "mentions": [
                    dict(
                        start=text.index(s),
                        end=text.index(s) + len(s),
                        type=kind,
                        source="name",
                    )
                    for s in surfaces
                ]
            }
        )
        return self.engine.prepare(
            request_id, text, detector, resolver=resolver or self.resolver
        )

    def test_early_collision_keeps_ranked_review_and_manual_confirmation(self):
        first = self.store.register("scope", "ORGANIZATION", "Studio A")
        second = self.store.register(
            "scope", "ORGANIZATION", "두 번째 제작사", aliases=["ＳＴＵＤＩＯ　Ａ"]
        )
        text = "010-1234-5678로 studio a에 전화했다."
        options = dict(kind="ORGANIZATION")
        before = self.prepare(text, ["studio a"], request_id="baseline", **options)
        self.assertEqual(self.judge.calls, 1)
        revision = self.store.revision("scope")
        after = self.prepare(text, ["studio a"], resolver=self.early, **options)
        self.assertEqual(self.judge.calls, 1)
        self.assertTrue(after["resolution"]["early_collision_review"])
        self.assertEqual(before["pending"], after["pending"])
        self.assertEqual(
            before["resolution"]["candidates"], after["resolution"]["candidates"]
        )
        self.assertEqual(
            {c["entity_id"] for c in after["pending"][0]["candidates"]},
            {first["entity_id"], second["entity_id"]},
        )
        self.assertEqual(after["mentions"][0], before["mentions"][0])  # phone
        self.assertEqual(before["mentions"][1]["evidence"], "studio a")
        self.assertEqual(
            after["mentions"][1], {**before["mentions"][1], "evidence": ""}
        )
        self.assertEqual(
            after["resolution"]["collision_review"],
            {"collisions": ["m2"], "dependent": []},
        )
        self.assertEqual(
            after, self.prepare(text, ["studio a"], resolver=self.early, **options)
        )
        self.assertEqual(after, self.prepare(text, ["studio a"], **options))
        self.assertEqual(
            before,
            self.prepare(
                text,
                ["studio a"],
                resolver=self.early,
                request_id="baseline",
                **options,
            ),
        )
        self.assertEqual(self.judge.calls, 1)
        with self.assertRaisesRegex(PrivacyError, "confirmation_required"):
            self.engine.finalize("request")
        with self.assertRaisesRegex(PrivacyError, "request_not_finalized"):
            self.engine.payload("request")
        self.assertEqual(self.store.revision("scope"), revision)
        confirmation = dict(
            request_id="request",
            local_fingerprint=after["local_fingerprint"],
            decisions=[
                dict(
                    mention_id="m2",
                    action="select_existing",
                    entity_id=second["entity_id"],
                )
            ],
        )
        with self.assertRaisesRegex(PrivacyError, "invalid_confirmation"):
            self.engine.finalize(
                "request",
                {**confirmation, "local_fingerprint": before["local_fingerprint"]},
            )
        wire = self.engine.finalize("request", confirmation)
        self.assertEqual(
            wire["masked_text"], f"[PHONE_001]로 {second['token']}에 전화했다."
        )
        self.assertEqual(self.engine.roundtrip("request"), text)

    def test_early_review_excludes_hints_manual_and_reference_sources(self):
        for _ in range(2):
            self.store.register("scope", "PERSON", "다온")
        for i, source in enumerate(
            ("registry_hint", "manual_review", "local_reference"), 1
        ):
            with self.subTest(source=source):
                mention = Mention("m1", "PERSON", "다온", 0, 2, source)
                plans, details = self.early.resolve(
                    "다온", [mention], self.store, "scope", "chat"
                )
                self.assertEqual(self.judge.calls, i)
                self.assertNotIn("early_collision_review", details)
                self.assertEqual(
                    plans["m1"]["basis"], "confirmed_typed_alias_collision"
                )

    def test_registry_collision_can_exceed_the_displayed_candidate_budget(self):
        for _ in range(2):
            self.store.register("scope", "PERSON", "다온")
        early = CollisionReviewResolver(
            CandidateRetriever(Encoder(), top_k=1),
            self.judge,
            early_collision_review=True,
        )
        result = self.prepare("다온에게", ["다온"], resolver=early)
        self.assertEqual(self.judge.calls, 0)
        self.assertTrue(result["resolution"]["candidates"]["m1"]["alias_overflow"])
        self.assertEqual(len(result["pending"][0]["candidates"]), 1)

    def test_production_defaults_to_early_review_with_explicit_baseline_opt_out(self):
        parser = argparse.ArgumentParser()
        add_link_options(parser)
        common = ["--link-context", "--link-e5-dir", "stub"]
        with patch("privacy_memory.semantic.E5Embedder", return_value=Encoder()):
            default_args = parser.parse_args(common)
            self.assertTrue(context_resolver(default_args).early_collision_review)
            self.assertFalse(
                context_resolver(
                    parser.parse_args([*common, "--no-early-collision-review"])
                ).early_collision_review
            )
            del default_args.early_collision_review
            self.assertTrue(context_resolver(default_args).early_collision_review)

    def test_production_person_collision_calls_judge_and_sends_without_confirmation(
        self,
    ):
        parser = argparse.ArgumentParser()
        add_link_options(parser)
        args = parser.parse_args(["--link-context", "--link-e5-dir", "stub"])
        first = self.store.register("scope", "PERSON", "김수정", aliases=["수정이"])
        second = self.store.register("scope", "PERSON", "이수정", aliases=["수정이"])
        with (
            patch("privacy_memory.semantic.E5Embedder", return_value=Encoder()),
            patch("privmask.linking.LocalLinkJudge", return_value=self.judge),
        ):
            resolver = context_resolver(args)
        text = "발표 팀원 수정이한테 말했다."
        result = self.prepare(text, ["수정이"], resolver=resolver)
        self.assertEqual(self.judge.calls, 1)
        self.assertEqual(result["pending"], [])
        payload = self.engine.finalize("request")
        self.assertEqual(
            payload["masked_text"],
            text.replace("수정이", payload["entity_refs"][0]["token"]),
        )
        self.assertIn(
            payload["entity_refs"][0]["token"], [first["token"], second["token"]]
        )

    def test_namesake_registered_while_judge_runs_requires_a_fresh_prepare(self):
        self.store.register("scope", "PERSON", "다온")
        decide = self.judge.decide

        def concurrent_registration(bundle):
            self.store.register("scope", "PERSON", "다온")
            return decide(bundle)

        self.judge.decide = concurrent_registration
        with self.assertRaisesRegex(PrivacyError, "stale_registry_prepare_new_request"):
            self.prepare("다온에게", ["다온"], resolver=self.early)
        fresh = self.prepare(
            "다온에게", ["다온"], resolver=self.early, request_id="fresh"
        )
        self.assertTrue(fresh["resolution"]["early_collision_review"])
        self.assertEqual(self.judge.calls, 1)

    def test_early_check_preserves_input_and_prompt_limits(self):
        for _ in range(2):
            self.store.register("scope", "PERSON", "다온")
        with self.assertRaisesRegex(PrivacyError, "link_input_budget_exceeded"):
            self.prepare("다온 " + "가" * 2200, ["다온"], resolver=self.early)
        self.early.max_prompt_chars = 8
        with self.assertRaisesRegex(PrivacyError, "link_prompt_budget_exceeded"):
            self.prepare("다온", ["다온"], resolver=self.early)
        self.assertEqual(self.judge.calls, 0)

    def test_benchmark_reports_a_real_judge_call_only_on_baseline(self):
        case = dict(
            id="held",
            text="다온이 왔다.",
            registry=[
                dict(key=key, type="PERSON", canonical="다온", label=label)
                for key, label in [("peer", "동료"), ("friend", "친구")]
            ],
            mentions=[
                dict(
                    type="PERSON",
                    surface="다온",
                    start=0,
                    end=2,
                    source="name",
                    target=None,
                )
            ],
            new_canonicals={},
        )
        rows = []
        for early in (False, True):
            store = LocalStore(":memory:")
            self.addCleanup(store.close)
            rows.append(
                evaluate_case(
                    case,
                    store,
                    GoldNames(case),
                    self.resolver.retriever,
                    self.judge,
                    collision_review=True,
                    early_collision_review=early,
                )
            )
        baseline, skipped = rows
        self.assertEqual([r["judge_calls"] for r in rows], [1, 0])
        self.assertEqual([r["early_collision_review"] for r in rows], [False, True])
        self.assertTrue(baseline["bundle_hash"])
        self.assertIsNone(skipped["bundle_hash"])
        for key in (
            "collision_review",
            "pending_sha256",
            "plans",
            "sent",
            "held",
            "exact",
            "answers",
        ):
            self.assertEqual(baseline[key], skipped[key])

    def test_mixed_document_cannot_emit_payload_and_all_explicit_dependents_are_pending(
        self,
    ):
        self.store.register("scope", "PERSON", "녹음 기사", aliases=["다온"])
        self.store.register("scope", "PERSON", "조명 기사", aliases=["다온"])
        self.store.register("scope", "PERSON", "시율")
        prior = self.store.revision("scope")
        prepared = self.prepare(
            "다온이 들어왔다. 그분이 자리에 앉았다. 시율도 옆에 섰다.",
            ["다온", "그분", "시율"],
            resolver=self.early,
        )
        self.assertEqual(self.judge.calls, 1)
        self.assertEqual(
            prepared["resolution"]["collision_review"],
            {"collisions": ["m1"], "dependent": ["m2"]},
        )
        self.assertEqual([p["mention_id"] for p in prepared["pending"]], ["m1", "m2"])
        self.assertEqual(prepared["mentions"][2]["action"], "select_existing")
        with self.assertRaisesRegex(PrivacyError, "confirmation_required"):
            self.engine.finalize("request")
        with self.assertRaisesRegex(PrivacyError, "request_not_finalized"):
            self.engine.payload("request")
        self.assertEqual(self.store.revision("scope"), prior)

    def test_same_spelling_on_person_and_org_remains_uncontested(self):
        self.store.register("scope", "PERSON", "신아", aliases=["해봄"])
        self.store.register("scope", "ORGANIZATION", "해봄")
        self.assertFalse(
            self.prepare("해봄에게 전해 주었다.", ["해봄"], resolver=self.early)[
                "pending"
            ]
        )
        self.assertEqual(self.judge.calls, 1)
        self.assertEqual(
            self.engine.finalize("request")["masked_text"],
            "[PERSON_001]에게 전해 주었다.",
        )

    def test_only_current_scope_and_user_confirmed_aliases_count(self):
        self.store.register("scope", "PERSON", "진이", aliases=["노을"])
        provisional = self.store.register("scope", "PERSON", "두리")
        self.store.alias("scope", provisional["entity_id"], "노을", "model_predicted")
        self.store.register("other", "PERSON", "노을")
        self.store.create("scope", "PERSON", "노을")
        prepared = self.prepare("노을이 와 줬다.", ["노을"], resolver=self.early)
        self.assertEqual(self.judge.calls, 1)
        self.assertEqual(
            prepared["resolution"]["collision_review"],
            {"collisions": [], "dependent": []},
        )
        self.assertFalse(prepared["pending"])
        self.assertEqual(
            self.engine.finalize("request")["masked_text"].count("[PERSON_"), 1
        )
