"""대상 연결의 결정·저장 경계를 검증한다. 모델 정확도 평가는 별도 실행한다."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from privmask.detection import Mention
from privmask.linking import ContextResolver, LocalLinkJudge
from privmask.local import LocalStore, MaskingEngine
from privmask.ner import explicit_mentions
from privmask.observations import observation_context
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever


class DeterministicEncoder:
    identity = "unit-test-encoder-v1"

    def __init__(self):
        self.calls = 0

    def embed(self, text):
        self.calls += 1
        return [1.0, 0.1 if "동창" in text else 0.9]

    embed_query = embed


class ScriptedJudge:
    identity = "unit-test-judge-v1"

    def __init__(self, decisions):
        self.decisions = decisions
        self.calls = 0
        self.bundle = None

    def decide(self, bundle):
        self.calls += 1
        self.bundle = bundle
        return {"decisions": self.decisions}


def decision(mid, action, target="", evidence="김민수"):
    return dict(mention_id=mid, action=action, target=target, evidence=evidence)


def detector(*surfaces, kind="PERSON"):
    class VerifiedSpans:
        source = "test_verified_spans"

        def detect(self, text):
            spans = []
            cursor = 0
            for surface in surfaces:
                start = text.index(surface, cursor)
                cursor = start + len(surface)
                spans.append((kind, start, cursor))
            return explicit_mentions(text, spans)

    return VerifiedSpans()


class ContextLinkingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "local.sqlite3")
        self.store = LocalStore(self.path)
        self.engine = MaskingEngine(self.store, "alice")
        self.encoder = DeterministicEncoder()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def resolver(self, decisions, top_k=5):
        return ContextResolver(
            CandidateRetriever(self.encoder, top_k), ScriptedJudge(decisions)
        )

    def test_shorter_detection_requires_choice_for_entire_confirmed_alias(self):
        peer = self.store.register("alice", "PERSON", "김수정", aliases=["수정이"])
        only = self.engine.prepare(
            "only", "수정이한테", detector("수정"), "unique_alias"
        )
        self.assertEqual(
            only["pending"][0]["candidates"][0]["entity_id"], peer["entity_id"]
        )
        other = self.store.register("alice", "PERSON", "이수정", aliases=["수정이"])
        text = "끝나고 수정이한테 물었어. 수정이는 웃었어."
        for mode in ("strict", "unique_alias"):
            prepared = self.engine.prepare(mode, text, detector("수정", "수정이"), mode)
            first, second = prepared["pending"]
            self.assertEqual(first["surface"], "수정이")
            self.assertEqual(second["surface"], "수정이")
            self.assertEqual(
                {c["entity_id"] for c in first["candidates"]},
                {peer["entity_id"], other["entity_id"]},
            )
            self.assertFalse(first["can_mark_not_entity"])
            self.assertEqual(
                prepared["mentions"][0]["basis"], "confirmed_alias_boundary"
            )
        # Keep both occurrences independent; only explicit choices bind their tokens.
        confirmation = {
            "request_id": mode,
            "local_fingerprint": prepared["local_fingerprint"],
            "decisions": [
                dict(mention_id="m1", action="not_entity"),
                dict(
                    mention_id="m2",
                    action="select_existing",
                    entity_id=other["entity_id"],
                ),
            ],
        }
        with self.assertRaisesRegex(PrivacyError, "not_entity_requires_registry_hint"):
            self.engine.finalize(mode, confirmation)
        confirmation["decisions"][0] = dict(
            mention_id="m1", action="select_existing", entity_id=peer["entity_id"]
        )
        expected = f"끝나고 {peer['token']}한테 물었어. {other['token']}는 웃었어."
        self.assertEqual(
            self.engine.finalize(mode, confirmation)["masked_text"], expected
        )
        self.assertEqual(self.engine.roundtrip(mode), text)

    def test_alias_boundary_preserves_model_choice_and_dependent_pronoun(self):
        peer = self.store.register("alice", "PERSON", "김수정", aliases=["수정이"])
        resolver = self.resolver(
            [
                decision("m1", "link_existing", peer["entity_id"], "수정이"),
                decision("m2", "link_mention", "m1", "걔"),
            ]
        )
        prepared = self.engine.prepare(
            "context",
            "수정이한테 물었어. 걔가 웃었어.",
            detector("수정", "걔"),
            resolver=resolver,
        )
        self.assertTrue(prepared["mentions"][0]["protected_alias"])
        self.assertEqual(prepared["pending"], [])
        self.assertEqual(
            self.engine.finalize("context")["masked_text"],
            f"{peer['token']}한테 물었어. {peer['token']}가 웃었어.",
        )

    def test_explicit_rereview_keeps_alias_hold_but_allows_other_edits(self):
        peer = self.store.register("alice", "PERSON", "김수정", aliases=["수정이"])
        text = "😀 수정이한테 오해라고 말했다."
        self.engine.prepare("first", text, detector("수정", "오해"), "unique_alias")
        whole = {"sentence_id": "s1", "type": "PERSON", "surface": "수정이"}
        for candidates in (
            [],
            [{**whole, "surface": "수정"}],
            [{**whole, "surface": "수정이한테"}],
            [{**whole, "type": "ORGANIZATION"}],
        ):
            with self.assertRaisesRegex(PrivacyError, "required_mask_released"):
                self.engine.review("first", "reject", candidates)
        self.engine.review("first", "review1", [whole])
        revised = self.engine.review("review1", "review2", [whole])
        self.assertEqual([p["surface"] for p in revised["pending"]], ["수정이"])
        self.assertFalse(revised["pending"][0]["can_mark_not_entity"])
        with self.assertRaisesRegex(PrivacyError, "confirmation_required"):
            self.engine.finalize("review2")
        confirm = {
            "request_id": "review2",
            "local_fingerprint": revised["local_fingerprint"],
            "decisions": [{"mention_id": "m1", "action": "not_entity"}],
        }
        with self.assertRaisesRegex(PrivacyError, "not_entity_requires_registry_hint"):
            self.engine.finalize("review2", confirm)
        confirm["decisions"] = [
            {
                "mention_id": "m1",
                "action": "select_existing",
                "entity_id": peer["entity_id"],
            }
        ]
        self.assertEqual(
            self.engine.finalize("review2", confirm)["masked_text"],
            "😀 [PERSON_001]한테 오해라고 말했다.",
        )
        self.assertEqual(self.engine.roundtrip("review2"), text)

    def test_alias_expansion_rejects_crossings_types_and_multiple_mentions(self):
        self.store.register("alice", "PERSON", "김수정", aliases=["수정이"])
        for recorder in (
            detector("정이한"),
            detector("수정", kind="ORGANIZATION"),
            detector("수", "정"),
        ):
            with self.assertRaisesRegex(PrivacyError, "alias_overlap_requires_review"):
                self.engine.prepare("ambiguous", "수정이한테", recorder)
        self.store.register("alice", "PERSON", "수정")
        with self.assertRaisesRegex(PrivacyError, "alias_overlap_requires_review"):
            self.engine.prepare("ambiguous", "수정이한테", detector("수정"))

    def test_observation_keeps_complete_correction_or_withholds_it(self):
        head = "민수와 졸업작품을 만들었다."
        correction = "다만 " + "자료를 찾아보니 " * 13 + "같은 조에 있었던 건 영수였다."
        text = head + " " + correction + " 그때 발표는 영수가 했어."
        self.assertEqual(observation_context(text, 0, 2), text)
        current = text.index("영수")
        self.assertEqual(observation_context(text, current, current + 2), text)
        self.assertEqual(observation_context(text + " 다만 " + "가" * 100, 0, 2), "")

    def test_old_observation_recovered_from_span_and_sent_to_judge(self):
        peer = self.store.register("alice", "PERSON", "민수")
        self.store.register("alice", "PERSON", "민수")
        resolver = self.resolver(
            [decision("m1", "link_existing", peer["entity_id"], "민수")]
        )
        clue = "😀 민수가 “졸업작품이야. 내가 만들었어”라고 말했다. 다만 실험실 발표는 다른 동창과 했다."
        self.engine.prepare("old", clue, detector("민수"), resolver=resolver)
        self.engine.finalize("old")
        self.store.db.execute("UPDATE link_observations SET context='민수와 졸'")
        self.store.db.execute("PRAGMA user_version=0")
        self.store.close()
        self.store = LocalStore(self.path)
        self.engine = MaskingEngine(self.store, "alice")
        self.store.db.executemany(
            "INSERT INTO link_observations VALUES (?,?,?,?,?,?,?,?)",
            [
                (
                    "alice",
                    f"n{i}",
                    "m1",
                    peer["entity_id"],
                    "work",
                    "민수",
                    "민수와 회식을 했다.",
                    "{}",
                )
                for i in range(100)
            ],
        )
        self.engine.prepare(
            "again",
            "졸업작품을 같이 만든 민수였어.",
            detector("민수"),
            resolver=resolver,
        )
        candidates = resolver.judge.bundle["mentions"][0]["candidates"]
        selected = next(c for c in candidates if c["entity_id"] == peer["entity_id"])
        self.assertEqual(selected["contexts"][0], clue)
        self.assertEqual(len(candidates), 2)
        self.assertFalse(
            next(
                c["contexts"] for c in candidates if c["entity_id"] != peer["entity_id"]
            )
        )
        self.encoder.identity = "replacement-encoder"
        before = self.encoder.calls
        self.engine.prepare(
            "after-model-change",
            "졸업작품을 같이 만든 민수였어.",
            detector("민수"),
            resolver=self.resolver([decision("m1", "create_new", evidence="민수")]),
        )
        self.assertGreater(self.encoder.calls, before)
        self.store.db.execute("DELETE FROM link_observations WHERE request_id='old'")
        self.engine.prepare(
            "after-delete",
            "졸업작품을 같이 만든 민수였어.",
            detector("민수"),
            resolver=resolver,
        )
        self.assertNotIn(clue, str(resolver.judge.bundle))

    def test_existing_reused_without_user_confirmation_and_survives_restart(self):
        entity = self.store.register("alice", "PERSON", "김민수", "회사 동료")
        resolver = self.resolver([decision("m1", "link_existing", entity["entity_id"])])
        text = "회사 동료 김민수와 밥을 먹었다"
        prepared = self.engine.prepare(
            "r1", text, detector("김민수"), resolver=resolver
        )
        self.assertEqual(prepared["pending"], [])
        # prepare에는 대상/관찰 변경이 없어야 한다.
        self.assertEqual(
            self.store.db.execute("SELECT count(*) FROM link_observations").fetchone()[
                0
            ],
            0,
        )
        wire = self.engine.finalize("r1")
        self.assertIn(entity["token"], wire["masked_text"])
        self.assertNotIn("resolution", wire)
        self.assertEqual(self.engine.roundtrip("r1"), text)
        self.assertEqual(self.engine.finalize("r1"), wire)
        again = self.engine.prepare("r1", text, detector("김민수"), resolver=resolver)
        self.assertEqual(again, prepared)
        self.assertEqual(resolver.judge.calls, 1)
        self.store.close()
        self.store = LocalStore(self.path)
        self.assertEqual(
            self.store.entity("alice", entity["entity_id"])["token"], entity["token"]
        )

    def test_new_name_alias_and_pronoun_share_one_token(self):
        text = "김민수와 민수는 밥을 먹었고 걔가 계산했다"
        resolver = self.resolver(
            [
                decision("m1", "create_new"),
                decision("m2", "link_mention", "m1"),
                decision("m3", "link_mention", "m2"),
            ]
        )
        prepared = self.engine.prepare(
            "r2", text, detector("김민수", "민수", "걔"), resolver=resolver
        )
        self.assertEqual(prepared["pending"], [])
        wire = self.engine.finalize("r2")
        entities = self.store.list_entities("alice")
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0]["status"], "provisional")
        self.assertEqual(wire["masked_text"].count(entities[0]["token"]), 3)
        self.assertEqual(self.engine.roundtrip("r2"), text)
        self.assertEqual(self.store.candidates("alice", "PERSON", "걔"), [])
        self.assertEqual(
            self.store.candidates("alice", "PERSON", "민수")[0]["alias_source"],
            "model_predicted",
        )
        self.assertEqual(
            self.store.db.execute("SELECT count(*) FROM link_observations").fetchone()[
                0
            ],
            3,
        )

    def test_homonyms_remain_separate(self):
        first = self.store.register("alice", "PERSON", "김민수", "회사 동료")
        second = self.store.register("alice", "PERSON", "김민수", "대학 동창")
        text = "대학 동창 김민수와 만났다"
        resolver = self.resolver([decision("m1", "link_existing", second["entity_id"])])
        self.engine.prepare("r3", text, detector("김민수"), resolver=resolver)
        wire = self.engine.finalize("r3")
        self.assertIn(second["token"], wire["masked_text"])
        self.assertNotIn(first["token"], wire["masked_text"])

    def test_ambiguity_gets_its_own_id(self):
        self.store.register("alice", "PERSON", "김민수")
        resolver = self.resolver([decision("m1", "create_new", evidence="민수")])
        self.engine.prepare(
            "r4", "김민수와 만났다", detector("김민수"), resolver=resolver
        )
        self.assertIn("[PERSON_002]", self.engine.finalize("r4")["masked_text"])
        self.assertEqual(len(self.store.list_entities("alice")), 2)

    def test_pronoun_alone_can_get_an_independent_id(self):
        resolver = self.resolver([decision("m1", "create_new", evidence="걔")])
        prepared = self.engine.prepare(
            "r5", "걔가 왔다", detector("걔"), resolver=resolver
        )
        self.assertEqual(prepared["pending"], [])
        self.assertEqual(self.store.list_entities("alice"), [])

    def test_invalid_llm_output_rejected_without_entity_writes(self):
        bad = [
            [decision("m1", "link_existing", "invented")],
            [decision("m1", "link_mention", "m1")],
            [decision("m1", "create_new", evidence="없는 원문")],
            [],
        ]
        for i, ds in enumerate(bad):
            with self.subTest(ds=ds), self.assertRaises(PrivacyError):
                self.engine.prepare(
                    f"bad{i}",
                    "김민수와 만났다",
                    detector("김민수"),
                    resolver=self.resolver(ds),
                )
        self.assertEqual(self.store.list_entities("alice"), [])

    def test_alias_overflow_creates_new_person(self):
        entities = [self.store.register("alice", "PERSON", "김민수") for _ in range(3)]
        resolver = self.resolver(
            [decision("m1", "link_existing", entities[0]["entity_id"])], top_k=2
        )

        # ID 정렬에 따라 잘린 후보를 선택하지 않도록 실제 반환 후보의 첫 대상을 선택한다.
        def decide(bundle):
            c = bundle["mentions"][0]["candidates"][0]
            return {"decisions": [decision("m1", "link_existing", c["entity_id"])]}

        resolver.judge.decide = decide
        p = self.engine.prepare(
            "overflow", "김민수와 만났다", detector("김민수"), resolver=resolver
        )
        self.assertEqual(p["pending"], [])
        self.assertEqual(len(p["resolution"]["candidates"]["m1"]["candidates"]), 2)

    def test_scope_isolation_cache_and_top_n(self):
        other = self.store.register("bob", "PERSON", "김민수")
        for i in range(4):
            self.store.register("alice", "PERSON", f"김민수{i}")
        retriever = CandidateRetriever(self.encoder, 2)
        m = Mention("m1", "PERSON", "민수", 0, 2, "test")
        one = retriever.search(self.store, "alice", m, "민수와 만났다", "session1")
        calls = self.encoder.calls
        two = retriever.search(self.store, "alice", m, "민수와 만났다", "session1")
        self.assertEqual(one, two)
        self.assertEqual(self.encoder.calls, calls)
        self.assertEqual(len(one["candidates"]), 2)
        self.assertNotIn(
            other["entity_id"], {c["entity_id"] for c in one["candidates"]}
        )

    def test_memory_revision_changes_during_inference_are_rejected(self):
        resolver = self.resolver([])

        def decide(bundle):
            self.store.register("alice", "PERSON", "별도 대상")
            return {"decisions": [decision("m1", "create_new")]}

        resolver.judge.decide = decide
        with self.assertRaisesRegex(PrivacyError, "stale_registry"):
            self.engine.prepare(
                "stale", "김민수와 만났다", detector("김민수"), resolver=resolver
            )

    def test_budget_does_not_silently_truncate(self):
        resolver = self.resolver([])
        with self.assertRaisesRegex(PrivacyError, "budget_exceeded"):
            self.engine.prepare(
                "long", "김민수 " + "가" * 2300, detector("김민수"), resolver=resolver
            )
        self.assertEqual(resolver.judge.calls, 0)

    def test_loopback_only_and_short_non_thinking_json(self):
        with self.assertRaises(PrivacyError):
            LocalLinkJudge("https://example.com/v1")
        judge = LocalLinkJudge(wire_format="compact")
        with patch("privmask.linking.chat", return_value="[]") as mock:
            self.assertEqual(
                judge.decide({"text": "", "mentions": []}), {"decisions": []}
            )
            self.assertTrue(mock.call_args.kwargs["local_only"])
            self.assertEqual(mock.call_args.kwargs["max_tokens"], 768)

    def test_undetected_references_do_not_become_masking_candidates(self):
        resolver = self.resolver([decision("m1", "create_new")])
        text = "김민수와 만났다. 걔가 연락했다. 우리 팀장이 왔다."
        prepared = self.engine.prepare(
            "no_reference_rule", text, detector("김민수"), resolver=resolver
        )
        self.assertEqual([m["surface"] for m in prepared["mentions"]], ["김민수"])
        self.assertEqual(
            self.engine.finalize("no_reference_rule")["masked_text"],
            "[PERSON_001]와 만났다. 걔가 연락했다. 우리 팀장이 왔다.",
        )

    def test_failed_finalize_rolls_back_new_entities_and_observations(self):
        resolver = self.resolver([decision("m1", "create_new")])
        self.engine.prepare(
            "rollback", "김민수 010-0000-1234", detector("김민수"), resolver=resolver
        )
        # 마지막 검증 실패는 토큰 발급·관찰 저장까지 되돌려야 한다.
        with patch(
            "privmask.local.validate_payload", side_effect=PrivacyError("test_failure")
        ):
            with self.assertRaisesRegex(PrivacyError, "test_failure"):
                self.engine.finalize("rollback")
        self.assertEqual(self.store.list_entities("alice"), [])
        self.assertEqual(
            self.store.db.execute("SELECT count(*) FROM link_observations").fetchone()[
                0
            ],
            0,
        )

    def test_manual_confirmation_overrides_pending_with_user_provenance(self):
        entity = self.store.register("alice", "ORGANIZATION", "새빛재단")
        p = self.engine.prepare(
            "manual",
            "재단을 방문했다",
            detector("재단", kind="ORGANIZATION"),
            resolver=self.resolver([decision("m1", "unresolved", evidence="")]),
        )
        self.engine.finalize(
            "manual",
            {
                "request_id": "manual",
                "local_fingerprint": p["local_fingerprint"],
                "decisions": [
                    {
                        "mention_id": "m1",
                        "action": "select_existing",
                        "entity_id": entity["entity_id"],
                    }
                ],
            },
        )
        source = self.store.candidates("alice", "ORGANIZATION", "재단")[0][
            "alias_source"
        ]
        self.assertEqual(source, "user_confirmed")

    def test_same_scope_followup_uses_observed_profile_and_session(self):
        resolver = self.resolver([decision("m1", "create_new")])
        self.engine.prepare(
            "first",
            "김민수와 회의했다",
            detector("김민수"),
            resolver=resolver,
            session_id="chat1",
        )
        first = self.engine.finalize("first")
        entity = self.store.list_entities("alice")[0]
        profiles = self.store.link_profiles("alice", "PERSON", "chat1")
        self.assertTrue(profiles[0]["recent_in_session"])
        self.assertIn("회의", profiles[0]["contexts"][0])
        self.assertFalse(
            self.store.link_profiles("alice", "PERSON", "chat2")[0]["recent_in_session"]
        )
        resolver = self.resolver(
            [decision("m1", "link_existing", entity["entity_id"], evidence="걔")]
        )
        self.engine.prepare(
            "second",
            "걔가 연락했다",
            detector("걔"),
            resolver=resolver,
            session_id="chat1",
        )
        second = self.engine.finalize("second")
        self.assertEqual(first["entity_refs"], second["entity_refs"])

    def test_institution_aliases_share_one_token_and_remain_model_predictions(self):
        from privmask.detection import ReviewedDetector

        entity = self.store.register("alice", "ORGANIZATION", "가람대학교")
        d = ReviewedDetector(
            [
                {"sentence_id": "s1", "surface": "가람대학교", "type": "ORGANIZATION"},
                {"sentence_id": "s2", "surface": "가람대", "type": "ORGANIZATION"},
            ],
            "source",
        )
        resolver = self.resolver(
            [
                decision(
                    "m1", "link_existing", entity["entity_id"], evidence="가람대학교"
                ),
                decision("m2", "link_mention", "m1", evidence="가람대 학식"),
            ]
        )
        text = "가람대학교에 갔다. 가람대 학식이 맛있었다."
        self.engine.prepare("org", text, d, resolver=resolver)
        p = self.engine.finalize("org")
        self.assertEqual(p["masked_text"].count(entity["token"]), 2)
        self.assertEqual(
            self.store.candidates("alice", "ORGANIZATION", "가람대")[0]["alias_source"],
            "model_predicted",
        )

    def test_existing_strict_and_unique_alias_paths_still_work(self):
        self.store.register("alice", "PERSON", "김민수")
        strict = self.engine.prepare("strict", "김민수와 만났다", detector("김민수"))
        self.assertEqual(len(strict["pending"]), 1)
        unique = self.engine.prepare(
            "unique", "김민수와 만났다", detector("김민수"), mode="unique_alias"
        )
        self.assertEqual(unique["pending"], [])
        self.assertIn("[PERSON_", self.engine.finalize("unique")["masked_text"])

    def test_runtime_does_not_silently_fallback_on_bad_model_json(self):
        with patch("privmask.linking.chat", return_value="not JSON"):
            with self.assertRaisesRegex(PrivacyError, "invalid_link_json"):
                LocalLinkJudge().decide({"text": "", "mentions": []})

    def test_explicit_other_person_gets_a_new_id(self):
        entity = self.store.register("alice", "PERSON", "김민수", "회사 동료")
        text = "오늘 처음 만난 다른 김민수와 인사했다"
        resolver = self.resolver([decision("m1", "link_existing", entity["entity_id"])])
        prepared = self.engine.prepare(
            "new_conflict", text, detector("김민수"), resolver=resolver
        )
        self.assertEqual(prepared["mentions"][0]["action"], "create_new")
        self.assertFalse(prepared["pending"])

    def test_unproven_short_alias_gets_a_separate_id(self):
        resolver = self.resolver(
            [
                decision("m1", "create_new"),
                decision("m2", "create_new", evidence="민수"),
            ]
        )
        prepared = self.engine.prepare(
            "split_alias",
            "김민수와 민수가 왔다",
            detector("김민수", "민수"),
            resolver=resolver,
        )
        self.assertEqual(prepared["mentions"][1]["action"], "create_new")
        self.assertIn(
            "[PERSON_002]", self.engine.finalize("split_alias")["masked_text"]
        )

    def test_unanchored_reference_cannot_select_arbitrary_existing_person(self):
        entity = self.store.register("alice", "PERSON", "김민수", "회사 동료")
        resolver = self.resolver(
            [decision("m1", "link_existing", entity["entity_id"], "걔")]
        )
        prepared = self.engine.prepare(
            "unanchored", "걔가 왔다", detector("걔"), resolver=resolver
        )
        self.assertEqual(prepared["mentions"][0]["action"], "create_new")
        self.assertFalse(prepared["pending"])


if __name__ == "__main__":
    unittest.main()
