"""초안의 사용자 출처·수정 버전·명시적 확정·중복 저장 방지를 확인한다."""

import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient
from test_conversation_memory import payload

from conversation.client import ConversationClient
from conversation.config import ConversationSettings
from conversation.diary import DiaryService
from conversation.service import ConversationService
from conversation.store import ConversationStore
from main import create_app
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import PrivacyError


class DiaryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ConversationStore(Path(self.temp.name) / "server.sqlite3")
        settings = ConversationSettings()
        responder = Mock()
        responder.respond.return_value = {
            "reply": "확인되지 않은 AI 행동 추측.",
            "action": "respond",
        }
        self.chat = ConversationService(self.store, responder, settings)
        self.diary = DiaryService(self.store, settings)
        self.sid = self.chat.create(
            "user-a", {"request_id": "create", "registry_id": "registry-a"}
        )["session_id"]
        self.message = payload("오늘 [PERSON_001]과 발표했다. 긴장했지만 뿌듯했다.")
        self.chat.turn(
            "user-a", self.sid, {"expected_revision": 0, "message": self.message}
        )

    def draft(self):
        return self.diary.execute(
            "user-a",
            self.sid,
            "draft",
            {"request_id": uuid.uuid4().hex, "expected_revision": 1},
        )

    def test_draft_uses_current_user_only_and_does_not_save_entry(self):
        value = self.draft()
        self.assertEqual(value["masked_text"], self.message["masked_text"])
        self.assertNotIn("AI 행동", value["masked_text"])
        self.assertIsNone(value["entry_id"])
        with self.store.transaction() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM diary_entries").fetchone()[0], 0
            )

    def test_edit_requires_masked_message_then_confirmation_is_idempotent(self):
        draft = self.draft()
        edited = payload("오늘 [PERSON_001]과 발표를 끝냈다. 질문은 세 개였다.")
        value = self.diary.execute(
            "user-a",
            self.sid,
            "edit_draft",
            {
                "request_id": edited["request_id"],
                "draft_id": draft["draft_id"],
                "expected_draft_revision": 1,
                "message": edited,
            },
        )
        request = {
            "request_id": uuid.uuid4().hex,
            "draft_id": draft["draft_id"],
            "expected_draft_revision": value["draft_revision"],
            "confirmed": True,
            "reviewed_source_ids": draft["source_request_ids"],
        }
        confirmed = self.diary.execute("user-a", self.sid, "confirm_diary", request)
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertEqual(confirmed["masked_text"], edited["masked_text"])
        self.assertEqual(
            self.diary.execute("user-a", self.sid, "confirm_diary", request), confirmed
        )
        with self.store.transaction() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM diary_entries").fetchone()[0], 1
            )

    def test_unconfirmed_and_cross_user_requests_are_rejected(self):
        draft = self.draft()
        with self.assertRaisesRegex(PrivacyError, "diary_confirmation_required"):
            self.diary.execute(
                "user-a",
                self.sid,
                "confirm_diary",
                {
                    "request_id": uuid.uuid4().hex,
                    "draft_id": draft["draft_id"],
                    "expected_draft_revision": 1,
                    "confirmed": False,
                    "reviewed_source_ids": draft["source_request_ids"],
                },
            )
        with self.assertRaisesRegex(PrivacyError, "conversation_not_found"):
            self.diary.execute(
                "other-user",
                self.sid,
                "draft",
                {"request_id": uuid.uuid4().hex, "expected_revision": 1},
            )

    def test_new_chat_turn_makes_old_draft_stale(self):
        draft = self.draft()
        self.chat.turn(
            "user-a",
            self.sid,
            {"expected_revision": 1, "message": payload("질문 수를 세 개로 고칠게.")},
        )
        with self.assertRaisesRegex(PrivacyError, "stale_diary_revision"):
            self.diary.execute(
                "user-a",
                self.sid,
                "confirm_diary",
                {
                    "request_id": uuid.uuid4().hex,
                    "draft_id": draft["draft_id"],
                    "expected_draft_revision": 1,
                    "confirmed": True,
                    "reviewed_source_ids": draft["source_request_ids"],
                },
            )

    def test_other_session_source_is_rejected(self):
        with self.assertRaisesRegex(PrivacyError, "invalid_diary_sources"):
            self.diary.execute(
                "user-a",
                self.sid,
                "draft",
                {
                    "request_id": uuid.uuid4().hex,
                    "expected_revision": 1,
                    "source_request_ids": ["other-session-message"],
                },
            )

    def test_http_client_create_edit_confirm_and_restore(self):
        settings = ConversationSettings(
            server_token="synthetic-service-token", scope="user-a"
        )
        app = create_app(conversation_settings=settings)
        app.state.conversation_runtime._service = self.chat
        local = LocalStore(Path(self.temp.name) / "local.sqlite3")
        self.addCleanup(local.close)
        local.register("user-a", "PERSON", "합성친구")
        engine = MaskingEngine(local, "user-a")
        messages = {
            "input": payload("오늘 [PERSON_001]과 발표했다.", "input"),
            "edit": payload("[PERSON_001]과 발표했고 질문은 세 개였다.", "edit"),
        }
        engine.payload = lambda rid: messages[rid]
        client = ConversationClient(
            engine, "http://localhost:8000", settings.server_token
        )
        with TestClient(app) as http:

            def request(method, path, body=None):
                response = http.request(
                    method,
                    path,
                    json=body,
                    headers={"Authorization": "Bearer " + settings.server_token},
                )
                if response.status_code >= 400:
                    raise PrivacyError(response.json()["error"])
                return response.json()

            client.request = request
            sid = client.create("client-create")["session_id"]
            client.send(sid, "input")
            draft = client.diary_draft(sid, "draft-create")
            self.assertIn("합성친구", draft["restored_text"])
            edited = client.diary_edit(
                sid, draft["draft_id"], draft["draft_revision"], "edit"
            )
            confirmed = client.diary_confirm(
                sid,
                draft["draft_id"],
                edited["draft_revision"],
                "confirm",
                draft["source_request_ids"],
            )
            self.assertEqual(confirmed["status"], "confirmed")
            self.assertEqual(client.diary_view(sid)["entry_id"], confirmed["entry_id"])

    def test_unmasked_contact_edit_is_rejected(self):
        draft = self.draft()
        edited = payload("연락처는 010-0000-1234다.")
        with self.assertRaisesRegex(PrivacyError, "unmasked_contact"):
            self.diary.execute(
                "user-a",
                self.sid,
                "edit_draft",
                {
                    "request_id": edited["request_id"],
                    "draft_id": draft["draft_id"],
                    "expected_draft_revision": 1,
                    "message": edited,
                },
            )
