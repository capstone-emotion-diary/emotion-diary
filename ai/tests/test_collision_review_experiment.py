import unittest

from privmask.collision_review import CollisionReviewResolver
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever
from scripts.evaluate_diary_pipelines import GoldNames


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

    def prepare(self, text, surfaces):
        detector = GoldNames(
            {
                "mentions": [
                    dict(
                        start=text.index(s),
                        end=text.index(s) + len(s),
                        type="PERSON",
                        source="name",
                    )
                    for s in surfaces
                ]
            }
        )
        return self.engine.prepare("request", text, detector, resolver=self.resolver)

    def test_mixed_document_cannot_emit_payload_and_all_explicit_dependents_are_pending(
        self,
    ):
        self.store.register("scope", "PERSON", "녹음 기사", aliases=["다온"])
        self.store.register("scope", "PERSON", "조명 기사", aliases=["다온"])
        self.store.register("scope", "PERSON", "시율")
        prior = self.store.revision("scope")
        prepared = self.prepare(
            "다온이 들어왔다. 그분이 자리에 앉았다. 시율도 옆에 섰다.", ["다온", "시율"]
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
        self.assertFalse(self.prepare("해봄에게 전해 주었다.", ["해봄"])["pending"])
        self.assertEqual(
            self.engine.finalize("request")["masked_text"],
            "[PERSON_001]에게 전해 주었다.",
        )

    def test_only_current_scope_and_user_confirmed_aliases_count(self):
        self.store.register("scope", "PERSON", "진이", aliases=["노을"])
        provisional = self.store.register("scope", "PERSON", "두리")
        self.store.alias("scope", provisional["entity_id"], "노을", "model_predicted")
        self.store.register("other", "PERSON", "노을")
        prepared = self.prepare("노을이 와 줬다.", ["노을"])
        self.assertEqual(
            prepared["resolution"]["collision_review"],
            {"collisions": [], "dependent": []},
        )
        self.assertFalse(prepared["pending"])
        self.assertEqual(
            self.engine.finalize("request")["masked_text"].count("[PERSON_"), 1
        )
