"""초안의 사용자 출처·수정 버전·명시적 확정·중복 저장 방지를 확인한다."""

import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from test_conversation_memory import payload

from conversation.client import ConversationClient
from conversation.config import ConversationSettings
from conversation.diary import DiaryService
from conversation.diary_context import SELECT, compact_sources, fragments
from conversation.responder import ConversationResponder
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

    def test_generate_writes_validated_diary_once_from_current_user_sources(self):
        settings = ConversationSettings(
            provider="bedrock",
            model_name="test-model",
            bedrock_region="ap-southeast-2",
            server_token="synthetic-service-token",
            scope="user-a",
        )
        app = create_app(conversation_settings=settings)
        app.state.conversation_runtime._service = self.chat
        path = f"/v1/conversations/{self.sid}"
        body = {"request_id": "gen", "expected_revision": 1}
        with (
            TestClient(
                app, headers={"Authorization": "Bearer " + settings.server_token}
            ) as http,
            patch(
                "conversation.responder.converse",
                return_value='{"reply":"오늘 [PERSON_001]과 발표해서 뿌듯했다.","action":"respond"}',
            ) as model,
        ):
            created = http.post(path + "/diary-generate", json=body)
            self.assertEqual(created.status_code, 200, created.text)
            value = created.json()
            self.assertEqual(
                value["masked_text"], "오늘 [PERSON_001]과 발표해서 뿌듯했다."
            )
            self.assertEqual(value["generation_mode"], "ai_diary")
            self.assertEqual(value["status"], "draft")
            self.assertEqual(
                http.post(path + "/diary-generate", json=body).json(), value
            )
            self.assertEqual(http.get(path + "/diary-draft").json(), value)
            evidence = http.get(path + "/diary-draft/sources").json()
            self.assertEqual(evidence["draft_id"], value["draft_id"])
            self.assertEqual(
                [item["request_id"] for item in evidence["sources"]],
                value["source_request_ids"],
            )
            self.assertTrue(all(item["masked_text"] for item in evidence["sources"]))

            model.assert_called_once()
            self.assertEqual(model.call_args.kwargs["allowed"], {"[PERSON_001]"})
            self.assertNotIn("확인되지 않은 AI", str(model.call_args.args[1]))

    def test_generation_discards_result_if_draft_changed_during_model_call(self):
        request = {"request_id": "gen", "expected_revision": 1}

        def intervening_draft(sources):
            self.draft()
            return "예전 상태로 만든 일기."

        with patch(
            "conversation.diary.ConversationResponder.compose_diary",
            side_effect=intervening_draft,
        ):
            with self.assertRaisesRegex(PrivacyError, "stale_diary_revision"):
                self.diary.execute("user-a", self.sid, "generate_diary", request)
        self.assertEqual(
            self.diary.view("user-a", self.sid)["generation_mode"], "user_excerpt"
        )

    def test_memory_refusal_preserves_same_turn_diary_evidence(self):
        mixed = payload(
            "지난 발표 이야기는 꺼내지 마. 오늘은 엽서에 ‘잘 지내?’라고 썼어."
        )
        self.chat.turn("user-a", self.sid, {"expected_revision": 1, "message": mixed})
        with patch.object(
            ConversationResponder, "compose_diary", return_value="엽서를 썼다."
        ) as writer:
            draft = self.diary.execute(
                "user-a",
                self.sid,
                "generate_diary",
                {
                    "expected_revision": 2,
                    "request_id": "generate",
                    "source_request_ids": [mixed["request_id"]],
                },
            )
        self.assertEqual(draft["source_request_ids"], [mixed["request_id"]])
        self.assertEqual(
            writer.call_args.args[0][0]["text"], "오늘은 엽서에 ‘잘 지내?’라고 썼어."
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

    def confirm(self, draft=None):
        draft = draft or self.draft()
        return self.diary.execute(
            "user-a",
            self.sid,
            "confirm_diary",
            {
                "request_id": uuid.uuid4().hex,
                "draft_id": draft["draft_id"],
                "expected_draft_revision": draft["draft_revision"],
                "confirmed": True,
                "reviewed_source_ids": draft["source_request_ids"],
            },
        )

    def close_source(self):
        self.chat.close(
            "user-a",
            self.sid,
            {
                "request_id": uuid.uuid4().hex,
                "expected_revision": 1,
            },
        )

    def test_confirmed_diary_replaces_raw_sources_after_close_and_survives_restart(
        self,
    ):
        draft = self.draft()
        edited = payload("[PERSON_001]과 발표 연습을 했다. 질문은 세 개였다.")
        draft = self.diary.execute(
            "user-a",
            self.sid,
            "edit_draft",
            {
                "request_id": edited["request_id"],
                "draft_id": draft["draft_id"],
                "expected_draft_revision": draft["draft_revision"],
                "message": edited,
            },
        )
        self.confirm(draft)
        self.assertEqual(self.store.memory_sources("user-a", "registry-a"), [])
        self.close_source()
        restarted = ConversationStore(self.store.path)
        sources = restarted.memory_sources("user-a", "registry-a")
        self.assertTrue(all(s["source_kind"] == "confirmed_diary" for s in sources))
        self.assertEqual(
            " ".join(s["masked_text"] for s in sources), edited["masked_text"]
        )
        self.assertEqual(restarted.memory_sources("other-user", "registry-a"), [])
        self.assertEqual(restarted.memory_sources("user-a", "other-registry"), [])
        from test_conversation_memory import TestEmbedder

        from conversation.memory import ConversationMemory, SQLiteVectorIndex

        memory = ConversationMemory(
            restarted,
            TestEmbedder(),
            SQLiteVectorIndex(Path(self.temp.name) / "vectors.sqlite3"),
        )
        found, status = memory.retrieve(
            "user-a",
            "registry-a",
            "[PERSON_001]과 발표 연습 기억나?",
            [],
            {"[PERSON_001]"},
        )
        self.assertEqual(status, "provided")
        self.assertEqual(found[0]["source_kind"], "confirmed_diary")
        self.assertEqual(
            memory.retrieve("user-a", "registry-a", "발표 기억나?", [], set())[0], []
        )
        memory.exclude("user-a", self.sid)
        self.assertEqual(restarted.memory_sources("user-a", "registry-a"), [])

    def test_unconfirmed_draft_is_not_a_memory_source(self):
        self.draft()
        self.close_source()
        sources = self.store.memory_sources("user-a", "registry-a")
        self.assertEqual([r["source_kind"] for r in sources], ["conversation_turn"])

    def test_amendment_invalidates_diary_and_reconfirmation_uses_corrected_source(self):
        self.close_source()
        draft = self.draft()
        self.confirm(draft)
        active = self.chat.create(
            "user-a", {"request_id": "new-session", "registry_id": "registry-a"}
        )["session_id"]
        corrected = payload("[PERSON_001]과 발표 연습을 했고 질문은 네 개였다.")
        self.chat.amend_memory(
            "user-a",
            self.sid,
            {
                "request_id": corrected["request_id"],
                "source_request_id": self.message["request_id"],
                "expected_memory_revision": 0,
                "message": corrected,
            },
        )
        self.assertEqual(self.store.memory_sources("user-a", "registry-a"), [])
        with self.assertRaisesRegex(PrivacyError, "conversation_memory_changed"):
            self.chat.view("user-a", active)
        with self.assertRaisesRegex(PrivacyError, "stale_diary_revision"):
            self.diary.view("user-a", self.sid)
        draft = self.draft()
        self.assertEqual(draft["masked_text"], corrected["masked_text"])
        self.confirm(draft)
        self.assertEqual(
            self.store.memory_sources("user-a", "registry-a")[0]["masked_text"],
            corrected["masked_text"],
        )

    def test_confirming_closed_diary_revokes_active_session_cache(self):
        self.close_source()
        active = self.chat.create(
            "user-a", {"request_id": "active-before-diary", "registry_id": "registry-a"}
        )["session_id"]
        self.confirm()
        with self.assertRaisesRegex(PrivacyError, "conversation_memory_changed"):
            self.chat.view("user-a", active)
        self.assertEqual(self.diary.view("user-a", self.sid)["status"], "confirmed")

    def test_existing_diary_database_migrates_without_losing_reviewed_entry(self):
        self.confirm()
        self.close_source()
        before = self.store.memory_sources("user-a", "registry-a")
        with self.store.transaction(write=True) as db:
            db.execute("ALTER TABLE diary_entries DROP COLUMN memory_versions")
            db.execute("ALTER TABLE diary_entries DROP COLUMN conversation_revision")
        migrated = ConversationStore(self.store.path)
        self.assertEqual(migrated.memory_sources("user-a", "registry-a"), before)

    def test_conversation_continued_after_confirmation_requires_new_diary_review(self):
        self.confirm()
        self.chat.turn(
            "user-a",
            self.sid,
            {
                "expected_revision": 1,
                "message": payload("발표 질문 수를 정정할게. 네 개였어."),
            },
        )
        self.chat.close(
            "user-a", self.sid, {"request_id": "close", "expected_revision": 2}
        )
        self.assertEqual(self.store.memory_sources("user-a", "registry-a"), [])

    def test_deleted_source_invalidates_diary_without_reviving_old_entry(self):
        self.close_source()
        self.confirm()
        self.chat.amend_memory(
            "user-a",
            self.sid,
            {
                "request_id": "delete-source",
                "source_request_id": self.message["request_id"],
                "expected_memory_revision": 0,
                "delete": True,
            },
        )
        self.assertEqual(self.store.memory_sources("user-a", "registry-a"), [])
        with self.assertRaisesRegex(PrivacyError, "diary_source_limit"):
            self.draft()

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
            with patch(
                "conversation.diary.ConversationResponder.compose_diary",
                return_value="[PERSON_001]와 함께 발표했다.",
            ):
                draft = client.diary_generate(sid, "generate")
            self.assertEqual(draft["restored_text"], "합성친구와 함께 발표했다.")
            self.assertEqual(draft["generation_mode"], "ai_diary")
            with self.assertRaisesRegex(PrivacyError, "invalid_conversation_response"):
                raw = {k: v for k, v in draft.items() if k != "restored_text"}
                client.restore_diary(sid, {**raw, "generation_mode": "other"})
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

    def test_long_diary_selects_only_ordered_source_text_and_keeps_latest_correction(
        self,
    ):
        inputs = (
            ["단서라서 이 문장을 남겨줘."]
            + [f"그다음에 {i}번째 종이를 펼쳤어." for i in range(34)]
            + ["작은 서점으로 정정할게."]
        )

        def select(window):
            self.assertTrue(all(part in inputs for part in window))
            return f"{len(window)},1"

        result = compact_sources(inputs, 420, select)
        self.assertEqual(result[0], inputs[0])
        self.assertEqual(result[-1], inputs[-1])
        self.assertEqual(result, sorted(set(result), key=inputs.index))
        with self.assertRaisesRegex(PrivacyError, "invalid_model_response"):
            compact_sources(inputs, 420, lambda _: "999")

    def test_oversize_single_utterance_keeps_masking_tokens_whole(self):
        text = ("앞" * 26 + "[PERSON_001]" + "뒤" * 26) * 9
        parts = list(fragments(text, 110))
        self.assertEqual("".join(parts), text)
        self.assertEqual(sum(part.count("[PERSON_001]") for part in parts), 9)

    def test_diary_that_fits_source_limit_but_not_prompt_uses_bounded_model_calls(self):
        settings = ConversationSettings(
            provider="bedrock",
            model_name="test",
            bedrock_region="ap-southeast-2",
            server_token="synthetic-service-token",
        )
        sources = [{"text": "오늘 [PERSON_001]이 수첩을 줬다."}]
        sources.extend({"text": "원고를 읽었다. " * 220} for _ in range(10))
        sources.append({"text": "장소는 서점으로 정정한다."})
        self.assertLess(sum(len(s["text"]) for s in sources), 20000)

        def answer(settings, messages, **options):
            self.assertLessEqual(
                sum(len(m["content"]) for m in messages), settings.max_prompt_chars
            )
            if options["response_guidance"] == SELECT:
                self.assertEqual(options["allowed"], set())
                count = len(json.loads(messages[-1]["content"]))
                return json.dumps({"reply": f"1,{count}", "action": "respond"})
            self.assertIn(sources[-1]["text"], json.loads(messages[-1]["content"]))
            self.assertIn("[PERSON_001]", options["allowed"])
            return '{"reply":"서점에서 [PERSON_001]이 수첩을 줬다.","action":"respond"}'

        with patch("conversation.responder.converse", side_effect=answer) as model:
            result = ConversationResponder(settings).compose_diary(sources)
        self.assertGreaterEqual(model.call_count, 2)
        self.assertIn("[PERSON_001]", result)
