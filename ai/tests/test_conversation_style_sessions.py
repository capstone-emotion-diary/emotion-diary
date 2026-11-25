"""세션 생성 때 고른 대화 방식이 저장되고 모든 턴에 쓰이는지 검증한다."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

from test_conversation_memory import payload

from conversation.api import failure
from conversation.config import ConversationSettings
from conversation.prompts import PROMPT_VERSION
from conversation.service import ConversationService
from conversation.store import ConversationStore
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
        self.create("create-guided")
        self.create("create-listening", style="listening")
        with self.assertRaises(PrivacyError) as caught:
            self.create("create-comforting", style="comforting")
        self.assertEqual(caught.exception.code, "conversation_style_not_configured")
        self.assertEqual(failure(caught.exception).status_code, 503)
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
