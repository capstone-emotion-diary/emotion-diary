"""New resolver → HTTP session A/B → memory → local restore, with scripted model I/O."""

import io
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from conversation.client import ConversationClient
from conversation.config import ConversationSettings
from conversation.memory import ConversationMemory, SQLiteVectorIndex
from conversation.service import ConversationService
from conversation.store import ConversationStore
from main import create_app
from privmask.detection import Mention
from privmask.linking import ContextResolver
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever
from scripts.chat import send_turn, talk


class FixedEmbedding:
    identity = "scripted-integration-embedding-not-model-quality"

    def embed(self, text):
        return [1.0, 0.0]

    embed_query = embed


class AssumedNameSpans:
    source = "scripted-name-spans-not-ner"

    def detect(self, text):
        if "합성민수" not in text:
            return []
        start = text.index("합성민수")
        return [
            Mention("m1", "PERSON", "합성민수", start, start + 4, "model_predicted")
        ]


class ScriptedJudge:
    identity = "scripted-link-judge-not-quality"

    def decide(self, bundle):
        return {
            "decisions": [
                {
                    "mention_id": m["mention_id"],
                    "action": "link_existing",
                    "target": m["candidates"][0]["entity_id"],
                    "evidence": m["surface"],
                }
                for m in bundle["mentions"]
            ]
        }


class LinkedConversationTest(unittest.TestCase):
    def test_demo_does_not_print_a_reply_on_send_failure(self):
        engine = Mock()
        engine.roundtrip.return_value = "합성민수와 발표했다."
        engine.payload.return_value = {"masked_text": "[PERSON_001]와 발표했다."}
        client = Mock()
        client.send.side_effect = PrivacyError("bedrock_outcome_unknown")
        with patch("sys.stdout", new_callable=io.StringIO) as terminal:
            with self.assertRaises(PrivacyError):
                send_turn(
                    SimpleNamespace(demo=True), engine, client, "session", "failed"
                )
        self.assertEqual(
            terminal.getvalue().splitlines(),
            [
                "원문 [failed]  합성민수와 발표했다.",
                "전송 문장  [PERSON_001]와 발표했다.",
            ],
        )
        client.send.assert_called_once_with("session", "failed")

    def test_cli_talk_then_restart_then_cross_session_recall(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as connections:
            settings = ConversationSettings(
                server_token="synthetic-integration-token",
                scope="user-a",
                memory_enabled=True,
            )
            store = ConversationStore(Path(directory) / "server.sqlite3")
            responder = Mock()
            responder.respond.return_value = {
                "reply": "[PERSON_001]과 발표 연습을 했군요.",
                "action": "respond",
            }
            memory = ConversationMemory(
                store,
                FixedEmbedding(),
                SQLiteVectorIndex(Path(directory) / "vectors.sqlite3"),
            )
            service = ConversationService(store, responder, settings, memory)
            app = create_app(conversation_settings=settings)
            app.state.conversation_runtime._service = service
            local_path = Path(directory) / "local.sqlite3"
            local = LocalStore(local_path)
            connections.callback(local.close)
            local.register("user-a", "PERSON", "합성민수")
            engine = MaskingEngine(local, "user-a")
            resolver = ContextResolver(
                CandidateRetriever(FixedEmbedding(), 5), ScriptedJudge()
            )
            with TestClient(app) as http:
                wires = []

                def transport(method, path, body=None):
                    wires.append(body)
                    response = http.request(
                        method,
                        path,
                        json=body,
                        headers={"Authorization": "Bearer " + settings.server_token},
                    )
                    self.assertLess(response.status_code, 400, response.text)
                    return response.json()

                client = ConversationClient(
                    engine, "http://localhost:8000", settings.server_token
                )
                client.request = transport
                args = SimpleNamespace(
                    session_id=None,
                    demo=True,
                    combined=False,
                    ner_dir=None,
                    detector_url="",
                    detector_model="",
                    strategy="verified",
                )
                with (
                    patch("scripts.chat.context_resolver", return_value=resolver),
                    patch(
                        "scripts.chat.build_detector",
                        return_value=AssumedNameSpans(),
                    ),
                    patch(
                        "builtins.input",
                        side_effect=["합성민수와 발표 연습을 했다.", ":quit"],
                    ),
                    patch("scripts.chat.output"),
                    patch("sys.stdout", new_callable=io.StringIO) as terminal,
                    patch(
                        "scripts.chat.Path",
                        side_effect=lambda value: Path(directory) / value,
                    ),
                ):
                    self.assertEqual(talk(args, engine, client), 0)
                message = next(
                    body["message"] for body in wires if body and "message" in body
                )
                lines = terminal.getvalue().splitlines()
                self.assertEqual(
                    lines,
                    [
                        f"원문 [{message['request_id']}]  합성민수와 발표 연습을 했다.",
                        f"전송 문장  {message['masked_text']}",
                        "서버 AI 답변  [PERSON_001]과 발표 연습을 했군요.",
                    ],
                )
                self.assertNotIn("합성민수", json.dumps(message, ensure_ascii=False))
                registry = client.registry_id
                local.close()
                local = LocalStore(local_path)
                connections.callback(local.close)
                engine = MaskingEngine(local, "user-a")
                client = ConversationClient(
                    engine, "http://localhost:8000", settings.server_token
                )
                client.request = transport
                self.assertEqual(client.registry_id, registry)
                sid = client.create("new-session")["session_id"]
                engine.prepare(
                    "recall",
                    "합성민수와 발표 연습했던 거 기억나?",
                    AssumedNameSpans(),
                    resolver=resolver,
                    session_id=sid,
                )
                engine.finalize("recall")
                result = client.send(sid, "recall")
                self.assertEqual(result["memory"]["status"], "provided")
                self.assertIn("합성민수", result["restored_text"])
                self.assertTrue(responder.respond.call_args.kwargs["memories"])
                count = responder.respond.call_count
                self.assertEqual(client.send(sid, "recall"), result)
                self.assertEqual(responder.respond.call_count, count)
                self.assertNotIn("합성민수", json.dumps(wires, ensure_ascii=False))
