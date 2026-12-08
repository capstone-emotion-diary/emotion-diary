"""세션의 현재 대화 방식과 각 턴에 실제 적용된 프롬프트를 검증한다."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient
from test_conversation_memory import payload

from conversation.api import failure
from conversation.config import ConversationSettings
from conversation.prompts import PROMPT_VERSION
from conversation.service import ConversationService
from conversation.store import ConversationStore
from main import create_app
from privmask.protocol import PrivacyError

ARN = "arn:aws:bedrock:ap-southeast-2:123456789012:prompt/GUIDEDPRMT:3"
LISTENING_ARN = "arn:aws:bedrock:ap-southeast-2:123456789012:prompt/LISTENPRMT:1"


class StyleSessionTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "sessions.sqlite3"
        self.responder = Mock()
        self.responder.respond.return_value = {"reply": "네.", "action": "respond"}
        self.service(ConversationSettings())

    def service(self, settings):
        self.store = ConversationStore(self.path)
        self.chat = ConversationService(self.store, self.responder, settings)

    def create(self, request_id="create-1", **extra):
        return self.chat.create("user", {"request_id": request_id, **extra})

    def turn(self, sid, revision=0, text="오늘 산책했어."):
        return self.chat.turn(
            "user", sid, {"expected_revision": revision, "message": payload(text)}
        )

    def test_create_response_shape_is_unchanged(self):
        for style in (None, "listening"):
            with self.subTest(style=style):
                extra = {} if style is None else {"style": style}
                response = self.create(f"create-{style}", **extra)
                # 앱과 client.py가 이 세 필드만 정확히 검사한다.
                self.assertEqual(set(response), {"session_id", "status", "revision"})

    def test_default_session_is_guided_and_calls_responder_as_before(self):
        sid = self.create()["session_id"]
        self.turn(sid)
        self.assertNotIn("style", self.responder.respond.call_args.kwargs)
        view = self.chat.view("user", sid)
        self.assertEqual(view["style"], "guided")
        self.assertEqual(view["turns"][0]["prompt_version"], PROMPT_VERSION)

    def test_selected_style_reaches_every_turn(self):
        for style in ("listening", "comforting"):
            with self.subTest(style=style):
                sid = self.create(f"create-{style}", style=style)["session_id"]
                self.turn(sid, 0)
                self.turn(sid, 1, "그리고 집에 왔어.")
                calls = self.responder.respond.call_args_list[-2:]
                self.assertEqual([c.kwargs["style"] for c in calls], [style, style])
                view = self.chat.view("user", sid)
                self.assertEqual(view["style"], style)
                self.assertEqual(
                    {t["prompt_version"] for t in view["turns"]},
                    {f"{PROMPT_VERSION}+{style}"},
                )

    def test_switch_preserves_history_and_applies_after_reopen(self):
        created = self.create()
        sid = created["session_id"]
        first = {"expected_revision": 0, "message": payload("오늘 산책했어.", "first")}
        reply = self.chat.turn("user", sid, first)
        change = {
            "request_id": "switch",
            "expected_revision": 1,
            "expected_style": "guided",
            "style": "listening",
        }
        expected = {"session_id": sid, "style": "listening", "revision": 1}
        self.assertEqual(self.chat.change_style("user", sid, change), expected)
        self.service(ConversationSettings())
        self.assertEqual(self.chat.change_style("user", sid, change), expected)
        self.assertEqual(self.create(), created)
        self.assertEqual(self.chat.turn("user", sid, first), reply)
        self.assertEqual(self.responder.respond.call_count, 1)
        self.turn(sid, 1, "집에 돌아왔어.")
        self.assertEqual(self.responder.respond.call_args.kwargs["style"], "listening")
        view = self.chat.view("user", sid)
        self.assertEqual((view["style"], view["revision"]), ("listening", 2))
        self.assertEqual(
            [t["prompt_version"] for t in view["turns"]],
            [PROMPT_VERSION, PROMPT_VERSION + "+listening"],
        )

    def test_change_is_refused_during_generation_on_another_connection(self):
        sid = self.create()["session_id"]
        second = ConversationService(
            ConversationStore(self.path), self.responder, ConversationSettings()
        )
        change = {
            "request_id": "switch",
            "expected_revision": 0,
            "expected_style": "guided",
            "style": "comforting",
        }

        def respond(*args, **kwargs):
            with self.assertRaises(PrivacyError) as caught:
                second.change_style("user", sid, change)
            self.assertEqual(caught.exception.code, "conversation_busy")
            return {"reply": "네.", "action": "respond"}

        self.responder.respond.side_effect = respond
        self.turn(sid)
        self.responder.respond.side_effect = None
        change["expected_revision"] = 1
        second.change_style("user", sid, change)
        self.turn(sid, 1, "날씨가 좋았어.")
        self.assertEqual(self.responder.respond.call_args.kwargs["style"], "comforting")

    def test_style_endpoint_authenticates_validates_and_rejects_stale_edits(self):
        app = create_app(
            conversation_settings=ConversationSettings(
                database=self.path, server_token="owner-service-token", scope="user"
            )
        )
        runtime = app.state.conversation_runtime
        runtime._service = self.chat
        sid = self.create()["session_id"]
        path = f"/v1/conversations/{sid}/style"
        change = {
            "request_id": "switch-1",
            "expected_revision": 0,
            "expected_style": "guided",
            "style": "listening",
        }
        owner = {"Authorization": "Bearer owner-service-token"}
        with TestClient(app) as http:

            def edit(**kwargs):
                return http.patch(path, json={**change, **kwargs}, headers=owner)

            self.assertEqual(http.patch(path, json=change).status_code, 401)
            runtime.accounts = Mock()
            runtime.accounts.scope.return_value = "someone_else"
            other = http.patch(
                path, json=change, headers={"Authorization": "Bearer other"}
            )
            self.assertEqual(other.status_code, 404)
            self.assertEqual(edit(style=[]).status_code, 422)
            self.assertEqual(edit(expected_revision=True).status_code, 422)
            self.assertEqual(edit(expected_revision=1).status_code, 409)
            self.assertEqual(
                edit().json(), {"session_id": sid, "style": "listening", "revision": 0}
            )
            self.assertEqual(edit(style="comforting").status_code, 409)
            self.assertEqual(
                edit(request_id="switch-2", style="comforting").status_code, 409
            )
            self.assertEqual(
                edit(
                    request_id="switch-2",
                    expected_style="listening",
                    style="comforting",
                ).status_code,
                200,
            )
            self.assertEqual(edit().status_code, 409)
            self.assertEqual(self.chat.view("user", sid)["style"], "comforting")
            self.chat.close("user", sid, {"request_id": "exit", "expected_revision": 0})
            self.assertEqual(
                edit(request_id="switch-3", expected_style="comforting").status_code,
                409,
            )

    def test_invalid_style_is_rejected(self):
        for value in ("quick", "", "Guided", None, 1):
            with self.subTest(value=value):
                with self.assertRaises(PrivacyError) as caught:
                    self.create("create-bad", style=value)
                self.assertEqual(caught.exception.code, "invalid_conversation_style")
                self.assertEqual(failure(caught.exception).status_code, 422)

    def test_same_request_id_with_other_style_conflicts(self):
        first = self.create()
        # 생략과 guided 명시는 같은 요청이다.
        self.assertEqual(self.create(style="guided"), first)
        with self.assertRaises(PrivacyError) as caught:
            self.create(style="listening")
        self.assertEqual(caught.exception.code, "request_id_conflict")
        listening = self.create("create-2", style="listening")
        self.assertEqual(self.create("create-2", style="listening"), listening)
        with self.assertRaises(PrivacyError):
            self.create("create-2")

    def test_managed_prompt_without_style_arn_refuses_at_creation(self):
        managed = ConversationSettings(
            provider="bedrock",
            bedrock_region="ap-southeast-2",
            bedrock_prompt_arn=ARN,
            bedrock_prompt_arn_listening=LISTENING_ARN,
        )
        self.service(managed)
        sid = self.create("create-guided")["session_id"]
        self.create("create-listening", style="listening")
        with self.assertRaises(PrivacyError) as caught:
            self.create("create-comforting", style="comforting")
        self.assertEqual(caught.exception.code, "conversation_style_not_configured")
        self.assertEqual(failure(caught.exception).status_code, 503)
        with self.assertRaises(PrivacyError) as change_error:
            self.chat.change_style(
                "user",
                sid,
                {
                    "request_id": "switch",
                    "expected_revision": 0,
                    "expected_style": "guided",
                    "style": "comforting",
                },
            )
        self.assertEqual(
            change_error.exception.code, "conversation_style_not_configured"
        )
        self.assertEqual(self.chat.view("user", sid)["style"], "guided")
        with closing(sqlite3.connect(self.path)) as db, db:
            count = db.execute("SELECT count(*) FROM conversations").fetchone()[0]
        self.assertEqual(count, 2)

    def test_managed_prompt_records_style_arn(self):
        managed = ConversationSettings(
            provider="bedrock",
            bedrock_region="ap-southeast-2",
            bedrock_prompt_arn=ARN,
            bedrock_prompt_arn_listening=LISTENING_ARN,
        )
        self.service(managed)
        sid = self.create(style="listening")["session_id"]
        self.turn(sid)
        turn = self.chat.view("user", sid)["turns"][0]
        self.assertEqual(turn["model_id"], LISTENING_ARN)
        self.assertEqual(turn["prompt_version"], LISTENING_ARN)

    def test_database_without_style_column_reads_as_guided(self):
        sid = self.create()["session_id"]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("ALTER TABLE conversations DROP COLUMN style")
            db.execute("ALTER TABLE conversations DROP COLUMN creation_style")
            db.execute("DROP TABLE conversation_style_changes")
            columns = {r[1] for r in db.execute("PRAGMA table_info(conversations)")}
        self.assertNotIn("style", columns)
        self.service(ConversationSettings())
        self.assertEqual(self.chat.view("user", sid)["style"], "guided")
        self.turn(sid)
        self.assertNotIn("style", self.responder.respond.call_args.kwargs)

    def test_errors_do_not_echo_input(self):
        secret = "민수랑-싸웠어"
        with self.assertRaises(PrivacyError) as caught:
            self.create(style=secret)
        body = json.loads(failure(caught.exception).body)
        self.assertNotIn(secret, json.dumps(body, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
