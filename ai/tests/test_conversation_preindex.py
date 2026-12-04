"""Saved memory is indexed once, with idempotence and source-policy coverage."""

import tempfile
import unittest
import uuid
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from conversation.config import ConversationSettings
from conversation.diary import DiaryService
from conversation.indexing import preindex_saved_session
from conversation.memory import ConversationMemory, SQLiteVectorIndex
from conversation.prompts import MEMORY_POLICY, messages_for
from conversation.responder import ConversationResponder
from conversation.service import ConversationService
from conversation.store import ConversationStore
from privmask.protocol import POLICY_VERSION, SCHEMA_VERSION, TYPES, refs_for


def payload(text):
    return {
        "schema_version": SCHEMA_VERSION,
        "policy_version": POLICY_VERSION,
        "request_id": uuid.uuid4().hex,
        "masked_text": text,
        "entity_refs": refs_for(text),
        "active_types": list(TYPES),
    }


class CountingEmbedder:
    identity = "save-fixture-v1"

    def __init__(self):
        self.documents = []

    def embed(self, text):
        self.documents.append(text)
        return [1.0, 0.0]

    def embed_query(self, text):
        return [1.0, 0.0]


class PreindexTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ConversationStore(Path(self.temp.name) / "source.sqlite3")
        self.index = SQLiteVectorIndex(Path(self.temp.name) / "vector.sqlite3")
        self.encoder = CountingEmbedder()
        self.memory = ConversationMemory(self.store, self.encoder, self.index)
        self.settings = ConversationSettings(
            server_token="test-service-only", memory_enabled=True
        )
        responder = Mock()
        responder.respond.return_value = {
            "reply": "말씀해 주셔서 감사해요.",
            "action": "respond",
        }
        self.chat = ConversationService(
            self.store, responder, self.settings, self.memory
        )
        self.diary = DiaryService(self.store, self.settings, self.memory)

    def session(self, text="점심을 먹었어.", scope="user"):
        sid = self.chat.create(
            scope, {"request_id": uuid.uuid4().hex, "registry_id": "registry"}
        )["session_id"]
        message = payload(text)
        self.chat.turn(scope, sid, {"expected_revision": 0, "message": message})
        return sid, message

    def confirm(self, sid, edit=None):
        draft = self.diary.execute(
            "user",
            sid,
            "draft",
            {"request_id": uuid.uuid4().hex, "expected_revision": 1},
        )
        if edit:
            message = payload(edit)
            draft = self.diary.execute(
                "user",
                sid,
                "edit_draft",
                {
                    "request_id": message["request_id"],
                    "draft_id": draft["draft_id"],
                    "expected_draft_revision": draft["draft_revision"],
                    "message": message,
                },
            )
        request = {
            "request_id": uuid.uuid4().hex,
            "draft_id": draft["draft_id"],
            "expected_draft_revision": draft["draft_revision"],
            "confirmed": True,
            "reviewed_source_ids": draft["source_request_ids"],
        }
        return self.diary.execute("user", sid, "confirm_diary", request), request

    def close(self, sid):
        request = {"request_id": uuid.uuid4().hex, "expected_revision": 1}
        self.chat.close("user", sid, request)
        return request

    def test_confirm_preindexes_but_does_not_expose_active_session(self):
        sid, _ = self.session()
        self.confirm(sid)
        self.assertEqual(self.encoder.documents, ["점심을 먹었어."])
        self.assertEqual(self.store.memory_sources("user", "registry"), [])
        self.assertEqual(
            self.memory.retrieve("user", "registry", "식사한 일을 기억해?", [], set()),
            ([], "empty"),
        )
        self.close(sid)
        found, status = self.memory.retrieve(
            "user", "registry", "식사한 일을 기억해?", [], set()
        )
        self.assertEqual(status, "provided")
        self.assertEqual(found[0]["source_kind"], "confirmed_diary")
        self.assertEqual(len(self.encoder.documents), 1)

    def test_confirmation_retry_does_not_reembed(self):
        sid, _ = self.session()
        saved, request = self.confirm(sid)
        self.assertEqual(
            self.diary.execute("user", sid, "confirm_diary", request), saved
        )
        self.assertEqual(len(self.encoder.documents), 1)

    def test_unconfirmed_draft_is_not_indexed(self):
        sid, _ = self.session()
        self.diary.execute(
            "user",
            sid,
            "draft",
            {"request_id": uuid.uuid4().hex, "expected_revision": 1},
        )
        self.assertEqual(self.encoder.documents, [])

    def test_confirmed_edit_replaces_raw_vector(self):
        sid, _ = self.session("점심에 국수를 먹었어.")
        self.close(sid)
        old = set(self.memory.chunks(self.store.memory_sources("user", "registry")))
        self.confirm(sid, edit="점심에 비빔밥을 먹었어.")
        self.assertEqual(self.index.get(self.encoder.identity, old), {})
        sources = self.store.memory_sources("user", "registry")
        self.assertEqual(
            [s["masked_text"] for s in sources], ["점심에 비빔밥을 먹었어."]
        )

    def test_new_diary_embeds_only_new_record(self):
        for i in range(4):
            sid, _ = self.session(f"점심에 메뉴 {i}번을 먹었어.")
            self.confirm(sid)
            self.close(sid)
        self.assertEqual(len(self.encoder.documents), 4)

    def test_amendment_updates_and_deletion_removes_vector(self):
        sid, original = self.session()
        self.close(sid)
        old_ids = set(self.memory.chunks(self.store.memory_sources("user", "registry")))
        message = payload("저녁을 먹었어.")
        self.chat.amend_memory(
            "user",
            sid,
            {
                "request_id": message["request_id"],
                "source_request_id": original["request_id"],
                "expected_memory_revision": 0,
                "message": message,
            },
        )
        self.assertEqual(self.index.get(self.encoder.identity, old_ids), {})
        current = set(self.memory.chunks(self.store.memory_sources("user", "registry")))
        self.assertEqual(len(self.index.get(self.encoder.identity, current)), 1)
        self.chat.amend_memory(
            "user",
            sid,
            {
                "request_id": uuid.uuid4().hex,
                "source_request_id": original["request_id"],
                "expected_memory_revision": 1,
                "delete": True,
            },
        )
        self.assertEqual(self.index.get(self.encoder.identity, current), {})

    def test_index_failure_keeps_saved_diary_and_retry_repairs(self):
        self.check_failed_index_retry(OSError("synthetic failure"))

    def test_masked_message_limit_checked_before_generation_or_retrieval(self):
        from privmask.protocol import PrivacyError

        sid = self.chat.create(
            "user", {"request_id": uuid.uuid4().hex, "registry_id": "registry"}
        )["session_id"]
        limit = self.settings.max_message_chars
        with patch.object(
            self.memory, "retrieve", return_value=([], "empty")
        ) as retrieve:
            with self.assertRaisesRegex(PrivacyError, "conversation_message_too_long"):
                self.chat.turn(
                    "user",
                    sid,
                    {
                        "expected_revision": 0,
                        "message": payload("🌱" * (limit + 1)),
                        "memory_entity_refs": [],
                    },
                )
            retrieve.assert_not_called()
            self.chat.responder.respond.assert_not_called()
            self.chat.turn(
                "user",
                sid,
                {
                    "expected_revision": 0,
                    "message": payload("🌱" * limit),
                    "memory_entity_refs": [],
                },
            )
            self.chat.responder.respond.assert_called_once()

    def test_replay_after_limit_is_lowered_preserves_accepted_and_unresolved_turns(
        self,
    ):
        from privmask.protocol import PrivacyError

        sid, message = self.session("🌱" * 2100)
        self.chat.settings = replace(self.settings, max_message_chars=100)
        replay = self.chat.turn(
            "user", sid, {"expected_revision": 0, "message": message}
        )
        self.assertEqual(replay["revision"], 1)
        self.chat.responder.respond.assert_called_once()
        next_turn = {"expected_revision": 1, "message": payload("가" * 101)}
        with self.assertRaisesRegex(PrivacyError, "conversation_message_too_long"):
            self.chat.turn("user", sid, next_turn)
        self.chat.settings = self.settings
        self.chat.responder.respond.side_effect = PrivacyError(
            "bedrock_outcome_unknown"
        )
        with self.assertRaisesRegex(PrivacyError, "bedrock_outcome_unknown"):
            self.chat.turn("user", sid, next_turn)
        self.chat.settings = replace(self.settings, max_message_chars=100)
        self.chat.responder.respond.side_effect = None
        with self.assertRaisesRegex(PrivacyError, "bedrock_outcome_unknown"):
            self.chat.turn("user", sid, next_turn)
        self.assertEqual(self.chat.responder.respond.call_count, 2)
        accepted = self.chat.turn(
            "user", sid, {**next_turn, "regenerate_after_attempt": 1}
        )
        self.assertEqual(accepted["revision"], 2)
        self.assertEqual(self.chat.responder.respond.call_count, 3)

    def test_onnx_failure_keeps_saved_diary_and_retry_repairs(self):
        try:
            from onnxruntime.capi.onnxruntime_pybind11_state import Fail
        except ImportError:
            # Exercise the same native exception contract in the model-free CI job.
            class Fail(Exception):
                __module__ = "onnxruntime.capi.onnxruntime_pybind11_state"

        self.check_failed_index_retry(Fail("inference failed"))

    def check_failed_index_retry(self, failure):
        sid, _ = self.session()
        with patch.object(self.encoder, "embed", side_effect=failure):
            saved, request = self.confirm(sid)
        self.assertEqual(saved["status"], "confirmed")
        with self.store.transaction() as db:
            self.assertEqual(
                tuple(
                    db.execute(
                        "SELECT status,error_code FROM memory_preindex_state"
                    ).fetchone()
                ),
                ("pending", "index_unavailable"),
            )
        self.assertEqual(
            self.diary.execute("user", sid, "confirm_diary", request), saved
        )
        self.assertEqual(len(self.encoder.documents), 1)
        with self.store.transaction() as db:
            self.assertEqual(
                tuple(
                    db.execute(
                        "SELECT status,error_code FROM memory_preindex_state"
                    ).fetchone()
                ),
                ("ready", ""),
            )
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM diary_entries").fetchone()[0], 1
            )

    def test_cross_user_indexing_cannot_read_session(self):
        from privmask.protocol import PrivacyError

        sid, _ = self.session()
        self.confirm(sid)
        with self.assertRaisesRegex(PrivacyError, "conversation_not_found"):
            preindex_saved_session(self.store, self.memory, "other-user", sid)

    def test_excluded_session_vectors_are_removed(self):
        sid, _ = self.session()
        self.confirm(sid)
        self.close(sid)
        ids = set(self.memory.chunks(self.store.memory_sources("user", "registry")))
        self.chat.exclude_memory("user", sid)
        self.assertEqual(self.index.get(self.encoder.identity, ids), {})
        self.assertEqual(self.store.memory_sources("user", "registry"), [])

    def test_restart_reuses_persisted_vectors(self):
        sid, _ = self.session()
        self.confirm(sid)
        self.close(sid)
        encoder = CountingEmbedder()
        restarted = ConversationMemory(
            ConversationStore(self.store.path),
            encoder,
            SQLiteVectorIndex(self.index.path),
        )
        records, status = restarted.retrieve(
            "user", "registry", "식사한 일을 기억해?", [], set()
        )
        self.assertEqual(status, "provided")
        self.assertEqual(len(records), 1)
        self.assertEqual(encoder.documents, [])

    def test_changed_model_identity_does_not_reuse_same_dimension_vectors(self):
        sid, _ = self.session()
        self.confirm(sid)
        self.close(sid)
        encoder = CountingEmbedder()
        encoder.identity = "save-fixture-v2"
        memory = ConversationMemory(self.store, encoder, self.index)
        with patch.object(encoder, "embed", return_value=[-1.0, 0.0]) as embed:
            with patch.object(encoder, "embed_query", return_value=[-1.0, 0.0]):
                records, status = memory.retrieve(
                    "user", "registry", "식사한 일을 기억해?", [], set()
                )
        self.assertEqual(status, "provided")
        self.assertEqual(len(records), 1)
        embed.assert_called_once()
        ids = set(memory.chunks(self.store.memory_sources("user", "registry")))
        self.assertEqual(
            list(self.index.get(encoder.identity, ids).values()), [[-1.0, 0.0]]
        )

    def test_changed_model_dimension_is_reindexed_on_save_retry(self):
        sid, _ = self.session()
        self.confirm(sid)
        self.close(sid)
        encoder = CountingEmbedder()
        encoder.identity = "save-fixture-3d"
        memory = ConversationMemory(self.store, encoder, self.index)
        with patch.object(encoder, "embed", return_value=[0.0, 0.0, 1.0]) as embed:
            self.assertTrue(preindex_saved_session(self.store, memory, "user", sid))
        embed.assert_called_once()
        ids = set(memory.chunks(self.store.memory_sources("user", "registry")))
        self.assertEqual(
            list(self.index.get(encoder.identity, ids).values()), [[0.0, 0.0, 1.0]]
        )

    def test_selective_policy_reaches_direct_and_managed_guidance(self):
        self.assertIn(MEMORY_POLICY, messages_for([], "안녕", set(), [])[0]["content"])
        from dataclasses import replace

        settings = replace(
            self.settings,
            provider="bedrock",
            bedrock_region="ap-southeast-2",
            bedrock_prompt_arn="arn:aws:bedrock:ap-southeast-2:123456789012:prompt/TESTPROMPT:1",
        )
        with patch(
            "conversation.responder.converse",
            return_value='{"reply":"말씀해 주셔서 감사해요.","action":"respond"}',
        ) as invoke:
            ConversationResponder(settings).respond(
                [], "점심을 먹었어.", set(), memories=[]
            )
        self.assertIn(MEMORY_POLICY, invoke.call_args.kwargs["response_guidance"])


if __name__ == "__main__":
    unittest.main()
