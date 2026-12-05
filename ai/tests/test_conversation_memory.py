"""기억의 소유권·개체 복원·제외·중복 요청과 실제 pgvector 연결을 검증한다."""

import os
import tempfile
import unittest
import uuid
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from conversation.client import ConversationClient
from conversation.config import ConversationSettings
from conversation.context import topic_overlap
from conversation.memory import (
    ConversationMemory,
    LazyConversationMemory,
    PostgresVectorIndex,
    SQLiteVectorIndex,
)
from conversation.protocol import turn_request
from conversation.service import ConversationService
from conversation.store import ConversationStore
from main import create_app
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import (
    POLICY_VERSION,
    SCHEMA_VERSION,
    TYPES,
    PrivacyError,
    refs_for,
)


def payload(text, request_id=None):
    return {
        "schema_version": SCHEMA_VERSION,
        "policy_version": POLICY_VERSION,
        "request_id": request_id or uuid.uuid4().hex,
        "masked_text": text,
        "entity_refs": refs_for(text),
        "active_types": list(TYPES),
    }


class TestEmbedder:
    """경계 검증 전용 fixture. 실제 검색 품질 검증에서는 E5를 따로 실행한다."""

    identity = "test-embedding-v1"

    def embed(self, text):
        return [1.0, 0.0] if "발표" in text else [0.0, 1.0]

    embed_query = embed


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ConversationStore(Path(self.temp.name) / "server.sqlite3")
        self.index = SQLiteVectorIndex(Path(self.temp.name) / "vectors.sqlite3")
        self.memory = ConversationMemory(self.store, TestEmbedder(), self.index)
        self.responder = Mock()
        self.responder.respond.return_value = {
            "reply": "이야기해 주셔서 감사해요.",
            "action": "respond",
        }
        self.settings = ConversationSettings(
            server_token="synthetic-service-token", memory_enabled=True
        )
        self.service = ConversationService(
            self.store, self.responder, self.settings, self.memory
        )

    def session(self, scope="user-a", registry="registry-a"):
        return self.service.create(
            scope, {"request_id": uuid.uuid4().hex, "registry_id": registry}
        )["session_id"]

    def send(self, session, text, scope="user-a", refs="[PERSON_001]", revision=0):
        body = {
            "expected_revision": revision,
            "message": payload(text),
            "memory_entity_refs": refs_for(refs),
        }
        return self.service.turn(scope, session, body), body

    def past(
        self,
        text="[PERSON_001]과 발표 연습을 해서 긴장이 줄었다.",
        scope="user-a",
        registry="registry-a",
    ):
        session = self.session(scope, registry)
        self.send(session, text, scope)
        self.service.close(
            scope, session, {"request_id": uuid.uuid4().hex, "expected_revision": 1}
        )
        return session

    def test_closed_server_record_is_retrieved_and_replay_does_not_regenerate(self):
        past = self.past()
        current = self.session()
        response, body = self.send(current, "내일 발표 때문에 긴장돼.")
        self.assertEqual(response["memory"]["status"], "provided")
        self.assertEqual(response["memory"]["sources"][0]["session_id"], past)
        self.assertEqual(response["allowed_entity_refs"], refs_for("[PERSON_001]"))
        self.assertIn(
            "발표 연습",
            self.responder.respond.call_args.kwargs["memories"][0]["masked_text"],
        )
        calls = self.responder.respond.call_count
        self.assertEqual(self.service.turn("user-a", current, body), response)
        self.assertEqual(self.responder.respond.call_count, calls)

    def test_memory_details_resolve_only_current_authorized_evidence(self):
        past = self.past()
        current = self.session()
        _, body = self.send(current, "내일 발표 때문에 긴장돼.")
        rid = body["message"]["request_id"]
        details = self.store.memory_details("user-a", current, rid)["sources"]
        self.assertEqual([r["session_id"] for r in details], [past])
        self.assertIn("발표 연습", details[0]["masked_text"])
        before = self.store.memory_details("user-a", past)
        self.assertTrue(before["closed"])
        with self.assertRaisesRegex(PrivacyError, "conversation_not_found"):
            self.store.memory_details("user-b", past)
        turn = before["turns"][0]
        self.service.amend_memory(
            "user-a",
            past,
            {
                "source_request_id": turn["request_id"],
                "request_id": "edit",
                "expected_memory_revision": turn["revision"],
                "message": payload("내일 연습한다.", "edit"),
            },
        )
        self.assertEqual(
            self.store.memory_details("user-a", current, rid)["sources"], []
        )
        after = self.store.memory_details("user-a", past)["turns"][0]
        self.assertEqual(after["masked_text"], "내일 연습한다.")
        self.assertEqual(after["revision"], 1)
        self.service.exclude_memory("user-a", past)
        self.assertTrue(self.store.memory_details("user-a", past)["excluded"])

    def test_same_token_in_other_user_or_registry_is_not_same_person(self):
        self.past(scope="user-b")
        self.past(registry="registry-b")
        response, _ = self.send(self.session(), "발표가 긴장돼.")
        self.assertEqual(response["memory"]["sources"], [])

    def test_active_session_is_not_a_memory_source(self):
        self.send(self.session(), "발표 준비를 했다.")
        response, _ = self.send(self.session(), "발표가 긴장돼.")
        self.assertEqual(response["memory"]["sources"], [])

    def test_unrestorable_entity_is_not_sent_to_model(self):
        self.past()
        response, _ = self.send(self.session(), "발표가 긴장돼.", refs="")
        self.assertEqual(response["memory"]["sources"], [])

    def test_explicit_other_person_does_not_match(self):
        self.past()
        response, _ = self.send(
            self.session(),
            "[PERSON_002]와 발표가 긴장돼.",
            refs="[PERSON_001] [PERSON_002]",
        )
        self.assertEqual(response["memory"]["sources"], [])

    def test_linked_people_share_recall_without_rewriting_sources(self):
        a, b, c = "[PERSON_001]", "[PERSON_002]", "[PERSON_003]"
        first = self.past(f"{a}과 발표 연습을 했다.")
        second = self.past(f"{b}와 발표 자료를 읽었다.")
        self.past(f"{c}와 발표 대본을 썼다.")
        refs = refs_for(f"{a} {b} {c}")
        body = {
            "message": payload(f"{a}과 했던 발표 기억나?"),
            "expected_revision": 0,
            "memory_entity_refs": refs,
            "person_token_groups": [[a, b]],
        }
        session = self.session()
        response = self.service.turn("user-a", session, body)
        self.assertEqual(
            {s["session_id"] for s in response["memory"]["sources"]}, {first, second}
        )
        shown = self.responder.respond.call_args.kwargs["memories"]
        self.assertTrue(
            all(a in r["masked_text"] and b not in r["masked_text"] for r in shown)
        )
        self.assertIn(
            b, self.store.memory_details("user-a", second)["turns"][0]["masked_text"]
        )
        for invalid in (
            [[a, a]],
            [[a, "[PERSON_004]"]],
            [[a, b], [b, c]],
            [[a, "[ORG_001]"]],
        ):
            with self.assertRaisesRegex(PrivacyError, "invalid_person_token_groups"):
                turn_request({**body, "person_token_groups": invalid}, 2000)
        response = self.service.turn(
            "user-a", self.session(), {**body, "use_memory": False}
        )
        self.assertFalse(response["memory"]["sources"])
        self.service.exclude_memory("user-a", second)
        response = self.service.turn("user-a", self.session(), body)
        self.assertEqual(
            {s["session_id"] for s in response["memory"]["sources"]}, {first}
        )

    def test_link_canonicalizes_model_history_only_and_respects_person_memory_rule(
        self,
    ):
        a, b = "[PERSON_001]", "[PERSON_002]"
        prior = self.past(f"{b}와 발표 연습을 했다.")
        sid = self.session()
        self.send(sid, f"{b}와 발표 자료를 만들었어.", refs=f"{a} {b}")
        body = {
            "message": payload(f"{a}의 과거 기억은 언급하지 마. {a}의 발표가 걱정돼."),
            "expected_revision": 1,
            "memory_entity_refs": refs_for(a + " " + b),
            "person_token_groups": [[a, b]],
        }
        result = self.service.turn("user-a", sid, body)
        history = self.responder.respond.call_args.args[0]
        self.assertIn(a, history[0]["payload"]["masked_text"])
        self.assertNotIn(b, history[0]["payload"]["masked_text"])
        self.assertIn(
            b, self.store.memory_details("user-a", sid)["turns"][0]["masked_text"]
        )
        self.assertNotIn(
            prior, [source["session_id"] for source in result["memory"]["sources"]]
        )

    def test_person_filter_does_not_accept_a_shared_organization(self):
        self.past("[PERSON_001]과 [ORG_001]에서 발표 연습을 했다.")
        response, _ = self.send(
            self.session(),
            "[PERSON_002]와 [ORG_001]에서 발표 연습을 하려 해.",
            refs="[PERSON_001] [PERSON_002] [ORG_001]",
        )
        self.assertEqual(response["memory"]["sources"], [])

    def test_omitted_person_uses_current_user_context_and_source_context(self):
        self.past("[PERSON_001]의 답장이 늦어 기다렸다.")
        other = self.session()
        self.send(
            other, "[PERSON_002]에게 답장을 기다렸다.", refs="[PERSON_001] [PERSON_002]"
        )
        self.send(other, "답장이 늦어서 장비 일정이 걱정됐다.", revision=1)
        self.service.close(
            "user-a", other, {"request_id": uuid.uuid4().hex, "expected_revision": 2}
        )
        current = self.session()
        self.send(
            current,
            "[PERSON_001]에게 답장을 기다리는 중이야.",
            refs="[PERSON_001] [PERSON_002]",
        )
        response, _ = self.send(
            current,
            "답장이 늦어서 기다리는 게 힘들어.",
            refs="[PERSON_001] [PERSON_002]",
            revision=1,
        )
        self.assertTrue(response["memory"]["sources"])
        self.assertTrue(
            all(s["session_id"] != other for s in response["memory"]["sources"])
        )

    def test_same_person_different_topic_and_style_instruction_do_not_retrieve(self):
        self.past("[PERSON_001]과 발표 연습을 했다.")
        for text in (
            "[PERSON_001]과 자동차 수리 견적을 알아봤어.",
            "이제부터 두 문장 존댓말로 답해줘.",
        ):
            response, _ = self.send(self.session(), text)
            self.assertEqual(response["memory"]["sources"], [])
        self.assertFalse(
            topic_overlap(
                "산책하며 특별한 만남은 없었고 약속 상태를 바꾸지 않았어.",
                "장비 교체나 결제는 하지 않았어.",
            )
        )

    def test_exclusion_cleanup_can_be_retried_after_index_error(self):
        past = self.past()
        index = SQLiteVectorIndex(self.store.path + ".vectors.sqlite3")
        memory = ConversationMemory(self.store, TestEmbedder(), index)
        memory.retrieve("user-a", "registry-a", "발표가 걱정돼.", [], {"[PERSON_001]"})
        ids = set(memory.chunks(self.store.memory_sources("user-a", "registry-a")))
        lazy = LazyConversationMemory(
            self.store,
            replace(
                self.settings, database=self.store.path, memory_sqlite_binary=False
            ),
        )
        with patch.object(
            SQLiteVectorIndex, "delete", side_effect=OSError("synthetic-index-outage")
        ):
            response = lazy.exclude("user-a", past)
        self.assertTrue(response["index_cleanup_pending"])
        self.assertEqual(self.store.memory_sources("user-a", "registry-a"), [])
        self.assertTrue(index.get(TestEmbedder.identity, ids))
        response = lazy.exclude("user-a", past)
        self.assertNotIn("index_cleanup_pending", response)
        self.assertEqual(index.get(TestEmbedder.identity, ids), {})

    def test_unrelated_query_and_wrapup_do_not_force_a_memory(self):
        self.past()
        for text in ("고양이 밥을 챙겼어.", "발표 얘기는 여기까지 마무리하자."):
            with self.subTest(text=text):
                response, _ = self.send(self.session(), text)
                self.assertEqual(response["memory"]["sources"], [])

    def test_previously_provided_memory_is_available_to_later_recall(self):
        self.past()
        session = self.session()
        first, _ = self.send(session, "발표가 걱정돼.")
        for revision in range(1, 13):
            self.send(session, "오늘 산책 이야기를 할게.", revision=revision)
        response, _ = self.send(
            session, "지난 발표 연습이 어땠는지 기억해줘.", revision=13
        )
        self.assertEqual(response["memory"]["sources"], first["memory"]["sources"])
        self.assertIn(
            "발표 연습",
            self.responder.respond.call_args.kwargs["memories"][0]["masked_text"],
        )

    def test_explicit_memory_optout_does_not_query_the_index(self):
        self.past()
        session = self.session()
        memory = self.service.memory
        self.service.memory = Mock()
        body = {
            "expected_revision": 0,
            "message": payload("발표가 걱정돼."),
            "memory_entity_refs": refs_for("[PERSON_001]"),
            "use_memory": False,
        }
        response = self.service.turn("user-a", session, body)
        self.service.memory.retrieve.assert_not_called()
        self.assertEqual(response["memory"]["status"], "disabled")
        self.service.memory = memory

    def test_numeric_correction_does_not_disable_all_memory(self):
        self.past()
        current = self.session()
        response, _ = self.send(
            current, "정정할게. 발표 질문은 두 개가 아니라 세 개였어."
        )
        self.assertEqual(response["memory"]["status"], "provided")

    def test_memory_refusal_can_be_reenabled_and_quoted_refusal_is_not_executed(self):
        self.past()
        current = self.session()
        response, _ = self.send(current, "지난주 이야기는 꺼내지 마.")
        self.assertEqual(response["memory"]["status"], "paused")
        response, _ = self.send(
            current,
            "이제 과거 기록은 다시 참고해도 돼. 발표 연습을 기억해줘.",
            revision=1,
        )
        self.assertEqual(response["memory"]["status"], "provided")
        other = self.session()
        response, _ = self.send(
            other,
            "메모에 '지난주 이야기는 꺼내지 마'라고 적혀 있었어. 지난 발표 연습을 기억해줘.",
        )
        self.assertEqual(response["memory"]["status"], "provided")

    def test_topic_refusal_does_not_disable_another_topic(self):
        self.past("[PERSON_001]과 발표 연습을 했다.")
        self.past("[PERSON_001]과 산책하며 길을 걸었다.")
        current = self.session()
        self.send(current, "과거 발표 이야기는 꺼내지 마.")
        response, _ = self.send(current, "지난 산책은 어땠지?", revision=1)
        self.assertEqual(response["memory"]["status"], "provided")
        self.assertTrue(
            all(
                "발표" not in m["masked_text"]
                for m in self.responder.respond.call_args.kwargs["memories"]
            )
        )

    def test_two_sentence_record_keeps_the_negation_in_context(self):
        self.past("발표 연습을 했다. 하지만 긴장이 줄지는 않았다.")
        response, _ = self.send(self.session(), "발표가 걱정돼.")
        self.assertEqual(response["memory"]["status"], "provided")
        self.assertIn(
            "줄지는 않았다",
            self.responder.respond.call_args.kwargs["memories"][0]["masked_text"],
        )

    def test_long_source_keeps_its_final_negation(self):
        text = (
            "발표 연습을 했다. "
            + "핵심을 적고 천천히 읽었다. " * 100
            + "하지만 실제 발표를 하거나 구매한 것은 아니다."
        )
        self.past(text)
        response, _ = self.send(self.session(), "발표 연습은 어땠어?")
        self.assertEqual(response["memory"]["status"], "provided")
        self.assertEqual(
            self.responder.respond.call_args.kwargs["memories"][0]["masked_text"], text
        )

    def test_direct_recall_includes_adjacent_preparation_despite_score_gap(self):
        class UnevenEmbedder:
            identity = "test-neighbor-v1"

            def embed(self, text):
                return [0.9, 0.4358898943540673] if "카드" in text else [1.0, 0.0]

            embed_query = embed

        old = self.session()
        for revision, text in enumerate(
            (
                "지난 발표 준비가 걱정됐어.",
                "카드 여섯 장에 핵심 단어를 적었어. 발표 결과는 아직 몰라.",
                "발표 준비는 연습 단계였어.",
            )
        ):
            self.send(old, text, revision=revision)
        self.service.close(
            "user-a", old, {"request_id": uuid.uuid4().hex, "expected_revision": 3}
        )
        self.service.memory = ConversationMemory(
            self.store, UnevenEmbedder(), self.index
        )
        self.send(self.session(), "지난 발표 준비를 기억해줘.")
        self.assertTrue(
            any(
                "카드 여섯 장" in r["masked_text"]
                for r in self.responder.respond.call_args.kwargs["memories"]
            )
        )

    def test_proactive_reference_does_not_revive_retracted_claim(self):
        session = self.session()
        self.send(session, "발표 연습이 도움이 됐다.")
        self.send(
            session, "정정할게. 발표 연습이 아니라 산책이 도움이 됐어.", revision=1
        )
        self.service.close(
            "user-a", session, {"request_id": uuid.uuid4().hex, "expected_revision": 2}
        )
        response, _ = self.send(self.session(), "발표가 걱정돼.")
        self.assertEqual(response["memory"]["sources"], [])

    def test_recall_keeps_correction_even_when_original_has_better_score(self):
        old = self.session()
        original = "월요일에 발표 연습을 했어."
        correction = "정정할게. 월요일이 아니라 화요일이었어."
        for i, text in enumerate((original, "돌아오는 길에 사과를 샀어.", correction)):
            self.send(old, text, revision=i)
        self.service.close(
            "user-a", old, {"request_id": "close", "expected_revision": 3}
        )
        self.send(self.session(), "지난 발표 연습이 언제였지?")
        records = self.responder.respond.call_args.kwargs["memories"]
        self.assertEqual([r["masked_text"] for r in records], [original, correction])

    def test_inaccessible_correction_cannot_expose_obsolete_original(self):
        self.past("지난 발표 대회에서 내가 상을 받았어.")
        self.past("정정할게. 지난 발표 대회에서 상을 받은 사람은 [PERSON_002]였어.")
        response, _ = self.send(
            self.session(), "지난 발표 대회 수상자를 기억해?", refs=""
        )
        self.assertFalse(response["memory"]["sources"])
        self.send(
            self.session(), "지난 발표 대회 수상자를 기억해?", refs="[PERSON_002]"
        )
        records = self.responder.respond.call_args.kwargs["memories"]
        self.assertEqual(len(records), 2)
        self.assertIn("[PERSON_002]", records[-1]["masked_text"])

    def test_exclusion_invalidates_active_history_cached_reply_and_index(self):
        past = self.past()
        current = self.session()
        _, body = self.send(current, "발표가 걱정돼.")
        self.service.exclude_memory("user-a", past)
        for request in (
            body,
            {**body, "expected_revision": 1, "message": payload("발표가 걱정돼.")},
        ):
            with self.assertRaisesRegex(
                PrivacyError, "conversation_memory_changed_start_new_session"
            ):
                self.service.turn("user-a", current, request)
        response, _ = self.send(self.session(), "발표가 걱정돼.")
        self.assertEqual(response["memory"]["sources"], [])
        self.assertEqual(self.store.memory_sources("user-a", "registry-a"), [])

    def test_exclusion_during_generation_prevents_commit(self):
        past = self.past()
        current = self.session()

        def exclude(*args, **kwargs):
            self.service.exclude_memory("user-a", past)
            return {"reply": "과거를 참고한 응답", "action": "respond"}

        self.responder.respond.side_effect = exclude
        with self.assertRaisesRegex(
            PrivacyError, "conversation_memory_changed_start_new_session"
        ):
            self.send(current, "발표가 걱정돼.")
        self.assertEqual(self.store.snapshot("user-a", current)[1], [])

    def test_source_scope_is_required_even_when_ids_are_known(self):
        past = self.past()
        with self.assertRaisesRegex(PrivacyError, "conversation_not_found"):
            self.service.exclude_memory("user-b", past)

    def test_individual_memory_amendment_delete_replay_and_epoch(self):
        old = self.past()
        source = self.store.memory_sources("user-a", "registry-a")[0]
        current = self.session()
        self.send(current, "발표 연습은 어땠지?")
        message = payload("발표 연습을 했지만 긴장이 줄지는 않았다.")
        request = {
            "request_id": message["request_id"],
            "source_request_id": source["request_id"],
            "expected_memory_revision": 0,
            "message": message,
        }
        result = self.service.amend_memory("user-a", old, request)
        self.assertEqual(result["memory_revision"], 1)
        self.assertEqual(self.service.amend_memory("user-a", old, request), result)
        amended = self.store.memory_sources("user-a", "registry-a")[0]
        self.assertNotEqual(source["source_id"], amended["source_id"])
        self.assertIn("줄지는 않았다", amended["masked_text"])
        with self.assertRaisesRegex(PrivacyError, "conversation_memory_changed"):
            self.service.view("user-a", current)
        with self.assertRaisesRegex(PrivacyError, "conversation_not_found"):
            self.service.amend_memory("user-b", old, request)
        deletion = {
            "request_id": uuid.uuid4().hex,
            "source_request_id": source["request_id"],
            "expected_memory_revision": 1,
            "delete": True,
        }
        self.service.amend_memory("user-a", old, deletion)
        self.assertEqual(self.store.memory_sources("user-a", "registry-a"), [])

    def test_individual_memory_cleanup_retry_preserves_corrected_vector(self):
        old = self.past()
        source = self.store.memory_sources("user-a", "registry-a")[0]
        self.send(self.session(), "발표 연습을 기억해줘.")
        message = payload("발표 연습의 일정은 취소됐다.")
        request = {
            "request_id": message["request_id"],
            "source_request_id": source["request_id"],
            "expected_memory_revision": 0,
            "message": message,
        }
        with patch.object(
            self.index, "delete", side_effect=OSError("synthetic-index-outage")
        ):
            response = self.service.amend_memory("user-a", old, request)
        self.assertTrue(response["index_cleanup_pending"])
        self.send(self.session(), "발표 연습은 어떻게 됐어?")
        new_ids = set(
            self.memory.chunks(self.store.memory_sources("user-a", "registry-a"))
        )
        self.assertTrue(self.index.get(TestEmbedder.identity, new_ids))
        result = self.service.amend_memory("user-a", old, request)
        self.assertNotIn("index_cleanup_pending", result)
        self.assertTrue(self.index.get(TestEmbedder.identity, new_ids))

    def test_source_creation_replay_cannot_change_registry(self):
        request = {"request_id": "create-1", "registry_id": "registry-a"}
        self.service.create("user-a", request)
        with self.assertRaisesRegex(PrivacyError, "request_id_conflict"):
            self.service.create("user-a", {**request, "registry_id": "registry-b"})

    def test_legacy_client_contract_stays_unchanged_and_is_not_a_memory_source(self):
        session = self.service.create("user-a", {"request_id": "legacy-create"})[
            "session_id"
        ]
        response = self.service.turn(
            "user-a",
            session,
            {"expected_revision": 0, "message": payload("발표 연습을 했다.")},
        )
        self.assertNotIn("memory", response)
        self.assertNotIn("memories", self.responder.respond.call_args.kwargs)
        self.service.close(
            "user-a", session, {"request_id": "legacy-close", "expected_revision": 1}
        )
        self.assertEqual(self.store.memory_sources("user-a", "registry-a"), [])

    def test_duplicate_or_malformed_memory_refs_are_rejected(self):
        for refs in (
            [{"type": "PERSON", "token": "[PERSON_001]"}] * 2,
            [{"type": "PERSON", "token": "not-a-token"}],
            [None],
        ):
            with self.assertRaises(PrivacyError):
                turn_request(
                    {
                        "expected_revision": 0,
                        "message": payload("안녕"),
                        "memory_entity_refs": refs,
                    },
                    2000,
                )

    def test_registry_survives_client_restart_and_past_entity_can_be_restored(self):
        path = Path(self.temp.name) / "local.sqlite3"
        store = LocalStore(path)
        self.addCleanup(store.db.close)
        store.register("demo", "PERSON", "합성친구")
        engine = MaskingEngine(store)
        client = ConversationClient(
            engine, "http://localhost:8000", "synthetic-service-token"
        )
        restarted = ConversationClient(
            engine, "http://localhost:8000", "synthetic-service-token"
        )
        self.assertEqual(client.registry_id, restarted.registry_id)
        entity = store.entity("demo", token="[PERSON_001]")
        bindings = {
            "[PERSON_001]": {k: entity[k] for k in ("entity_id", "canonical", "label")}
        }
        body = {"expected_revision": 0, "memory_entity_refs": refs_for("[PERSON_001]")}
        response = {
            "session_id": "session-1",
            "request_id": "request-1",
            "revision": 1,
            "masked_reply": "[PERSON_001]과 연습하셨죠.",
            "action": "respond",
            "allowed_entity_refs": refs_for("[PERSON_001]"),
            "response_source": "model",
            "memory": {"status": "provided", "sources": []},
        }
        restored = client.restore_response(
            "session-1", "request-1", body, bindings, response
        )
        self.assertIn("합성친구", restored["restored_text"])
        response["allowed_entity_refs"] = refs_for("[PERSON_002]")
        with self.assertRaisesRegex(PrivacyError, "invalid_conversation_refs"):
            client.restore_response("session-1", "request-1", body, bindings, response)

    def test_http_client_roundtrip_retrieves_server_history_without_uploading_names(
        self,
    ):
        app = create_app(conversation_settings=self.settings)
        app.state.conversation_runtime._service = self.service
        local = LocalStore(Path(self.temp.name) / "phone.sqlite3")
        self.addCleanup(local.close)
        local.register("demo", "PERSON", "합성친구")
        local.db.execute("UPDATE entities SET status='provisional'")
        engine = MaskingEngine(local)
        messages = {
            "past": payload("[PERSON_001]과 발표 연습을 해서 긴장이 줄었다.", "past"),
            "today": payload("내일 발표 때문에 또 긴장돼.", "today"),
        }
        engine.payload = lambda request_id: messages[request_id]
        client = ConversationClient(
            engine, "http://127.0.0.1:8000", self.settings.server_token
        )
        sent = []
        with TestClient(app) as http:

            def request(method, path, body=None):
                sent.append(str(body))
                response = http.request(
                    method,
                    path,
                    json=body,
                    headers={"Authorization": "Bearer " + self.settings.server_token},
                )
                if response.status_code >= 400:
                    raise PrivacyError(response.json()["error"])
                return response.json()

            client.request = request
            old = client.create("create-past")["session_id"]
            client.send(old, "past")
            client.close(old, "close-past")
            self.responder.respond.return_value = {
                "reply": "지난번에는 [PERSON_001]과 발표 연습을 하셨죠.",
                "action": "respond",
            }
            current = client.create("create-today")["session_id"]
            result = client.send(current, "today")
            self.assertEqual(result["memory"]["status"], "provided")
            self.assertIn("합성친구", result["restored_text"])
            self.assertNotIn("합성친구", str(sent))
            client.exclude_memory(old)
            with self.assertRaisesRegex(PrivacyError, "conversation_memory_changed"):
                client.send(current, "today")
            response = http.post(
                f"/v1/conversations/{current}/turns",
                json={"expected_revision": 1, "message": payload("계속 얘기하자.")},
                headers={"Authorization": "Bearer " + self.settings.server_token},
            )
            self.assertEqual(response.status_code, 409)


@unittest.skipUnless(
    os.environ.get("TEST_MEMORY_POSTGRES_DSN"),
    "PostgreSQL 통합 검증용 DSN이 설정되지 않음",
)
class PostgresIndexTest(unittest.TestCase):
    def test_real_vector_distance_filter_and_delete(self):
        index = PostgresVectorIndex(os.environ["TEST_MEMORY_POSTGRES_DSN"])
        model, first, second, foreign = [uuid.uuid4().hex for _ in range(4)]
        try:
            index.put(
                model, {first: [1.0, 0.0], second: [0.0, 1.0], foreign: [1.0, 0.0]}
            )
            vectors = index.get(model, {first, second})
            self.assertNotIn(foreign, vectors)
            nearest = index.nearest(model, [1.0, 0.0], vectors, 2)
            self.assertEqual(nearest[0][1], first)
            self.assertAlmostEqual(nearest[0][0], 1.0)
            index.delete({first})
            self.assertEqual(index.get(model, {first}), {})
            self.assertEqual(index.get("other-model", {second}), {})
        finally:
            index.delete({first, second, foreign})


if __name__ == "__main__":
    unittest.main()
