import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_context_linking import DeterministicEncoder, ScriptedJudge, decision, detector

from privmask.linking import ContextResolver
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever


class ProfileRelationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "local.sqlite3"
        self.store = LocalStore(self.path)
        self.addCleanup(lambda: self.store.close())
        self.engine = MaskingEngine(self.store, "reader")
        self.retriever = CandidateRetriever(DeterministicEncoder())
        self.yerin = self.store.register(
            "reader", "PERSON", "한예린", "도서관 자원봉사"
        )["entity_id"]

    def prepare(self, key, text, name="한예린", action="link_existing"):
        target = self.yerin if action == "link_existing" else ""
        judge = ScriptedJudge([decision("m1", action, target, name)])
        return self.engine.prepare(
            key,
            text,
            detector(name),
            resolver=ContextResolver(self.retriever, judge),
            session_id=key,
        )

    def turn(self, key, text):
        self.prepare(key, text)
        return self.engine.finalize(key)

    def profile(self):
        return next(
            p
            for p in self.store.link_profiles("reader", "PERSON", "next", "친구")
            if p["entity_id"] == self.yerin
        )

    def test_add_correct_and_reactivate_retains_only_current_search_evidence(self):
        first = "한예린은 내 대학 친구야."
        second = "한예린은 내 등산 친구이기도 해."
        correction = "한예린은 대학 친구가 아니라 고등학교 친구야."
        self.turn("first", first)
        self.assertIn("대학 친구", self.profile()["label"])
        self.turn("extra", second)
        self.assertIn("등산 친구", self.profile()["label"])
        self.prepare("fix", correction)
        self.assertNotIn("고등학교 친구", self.profile()["label"])
        wire = self.engine.finalize("fix")
        self.assertEqual(wire, self.engine.finalize("fix"))
        self.assertEqual(correction, self.engine.roundtrip("fix"))
        self.store.close()
        self.store = LocalStore(self.path)
        self.engine = MaskingEngine(self.store, "reader")
        profile = self.profile()
        self.assertIn("고등학교 친구", profile["label"])
        self.assertIn("등산 친구", profile["label"])
        self.assertIn("도서관 자원봉사", profile["label"])
        self.assertNotIn("대학 친구", profile["label"])
        self.assertNotIn(first, profile["contexts"])
        self.assertNotIn(correction, profile["contexts"])
        self.assertIn(second, profile["contexts"])
        self.assertEqual(
            [first, second, correction],
            [
                r[0]
                for r in self.store.db.execute(
                    "SELECT context FROM link_observations ORDER BY rowid"
                )
            ],
        )
        self.turn("restore", "한예린은 내 대학 친구이기도 해.")
        profile = self.profile()
        self.assertIn("대학 친구", profile["label"])
        self.assertNotIn(first, profile["contexts"])
        self.assertNotIn(correction, profile["contexts"])
        self.assertIn("한예린은 내 대학 친구이기도 해.", profile["contexts"])

    def test_new_person_and_legacy_manual_label(self):
        self.prepare("new", "김윤서는 내 대학 친구야.", "김윤서", "create_new")
        self.engine.finalize("new")
        person = self.store.candidates("reader", "PERSON", "김윤서")[0]
        self.assertEqual(person["status"], "provisional")
        self.assertIn("대학 친구", person["label"])

        original = "사진부 총무 / 대학 친구"
        self.store.db.execute(
            "UPDATE entities SET label=? WHERE entity_id=?", (original, self.yerin)
        )
        self.turn("overwrite", "한예린은 대학 친구가 아니라 고등학교 친구야.")
        profile = self.profile()
        self.assertIn("고등학교 친구", profile["label"])
        self.assertIn("사진부 총무", profile["label"])
        self.assertNotIn("대학 친구", profile["label"])
        self.assertEqual(
            self.store.db.execute(
                "SELECT base_label FROM entity_relation_profiles WHERE entity_id=?",
                (self.yerin,),
            ).fetchone()[0],
            original,
        )

    def test_ambiguous_given_name_requires_explicit_target_for_profile_write(self):
        other = self.store.register("reader", "PERSON", "정예린")["entity_id"]
        statement = "예린은 내 대학 친구야."
        self.prepare("guessed", statement, "예린")
        self.engine.finalize("guessed")
        self.assertNotIn("대학 친구", self.profile()["label"])
        self.assertNotIn(statement, self.profile()["contexts"])
        p = self.prepare("checked", statement, "예린", "unresolved")
        self.engine.finalize(
            "checked",
            {
                "request_id": "checked",
                "local_fingerprint": p["local_fingerprint"],
                "decisions": [
                    {
                        "mention_id": "m1",
                        "action": "select_existing",
                        "entity_id": self.yerin,
                    }
                ],
            },
        )
        self.assertIn("대학 친구", self.profile()["label"])
        self.assertEqual(self.store.entity("reader", other)["label"], "")

    def test_isolated_identity_scope_and_retraction_without_replacement(self):
        other = self.store.register("other", "PERSON", "정예린", "대학 친구")
        self.prepare("given", "예린은 내 대학 친구야.", "예린")
        self.engine.finalize("given")
        self.assertIn("대학 친구", self.profile()["label"])
        self.turn("retract", "한예린은 대학 친구가 아니야.")
        self.assertNotIn("대학 친구", self.profile()["label"])
        self.assertEqual(self.profile()["contexts"], [])
        self.assertEqual(
            self.store.entity("other", other["entity_id"])["label"], "대학 친구"
        )

    def test_failed_finalize_rolls_back_fact_and_search_retirement(self):
        self.turn("old", "한예린은 내 대학 친구야.")
        before = self.profile()
        self.prepare("edit", "한예린은 대학 친구가 아니라 고등학교 친구야.")
        with (
            patch("privmask.local.validate_payload", side_effect=PrivacyError("test")),
            self.assertRaises(PrivacyError),
        ):
            self.engine.finalize("edit")
        self.assertEqual(self.profile(), before)

    def test_pronoun_query_uses_searchable_contexts_and_actual_session_recency(self):
        first = "한예린과 책을 골랐어."
        self.turn("meeting", first)
        self.turn("college", "한예린은 내 대학 친구야.")
        self.turn("correction", "한예린은 대학 친구가 아니라 고등학교 친구야.")
        profile = self.store.link_profiles("reader", "PERSON", "meeting")[0]
        self.assertEqual(profile["contexts"], [first])
        self.assertFalse(profile["recent_in_session"])
        self.assertTrue(
            self.store.link_profiles("reader", "PERSON", "correction")[0][
                "recent_in_session"
            ]
        )

    def test_manual_choice_on_pronoun_does_not_create_a_profile_fact(self):
        p = self.prepare("pronoun", "그분은 내 대학 친구야.", "그분", "unresolved")
        self.engine.finalize(
            "pronoun",
            {
                "request_id": "pronoun",
                "local_fingerprint": p["local_fingerprint"],
                "decisions": [
                    {
                        "mention_id": "m1",
                        "action": "select_existing",
                        "entity_id": self.yerin,
                    }
                ],
            },
        )
        self.assertNotIn("대학 친구", self.profile()["label"])
