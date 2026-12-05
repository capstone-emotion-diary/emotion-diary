"""Headless Android TypeScript adapter → real HTTP API/SQLite; scripted models only."""

import json
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

import uvicorn
from test_conversation_linking import FixedEmbedding

from conversation.config import ConversationSettings
from conversation.memory import ConversationMemory, SQLiteVectorIndex
from conversation.service import ConversationService
from conversation.store import ConversationStore
from main import create_app


class AndroidConversationTest(unittest.TestCase):
    def test_mask_diary_restart_recall_exclude_over_http(self):
        node = shutil.which("node")
        if (
            not node
            or int(
                subprocess.check_output([node, "--version"], text=True)
                .strip()
                .lstrip("v")
                .split(".")[0]
            )
            < 24
        ):
            self.skipTest(
                "Node 24 required for the Android TypeScript adapter; CI installs it"
            )
        with tempfile.TemporaryDirectory() as directory:
            settings = ConversationSettings(
                server_token="synthetic-integration-token",
                scope="user-a",
                memory_enabled=True,
            )
            store = ConversationStore(Path(directory) / "server.sqlite3")
            responder = Mock()

            def respond(turns, text, allowed, *, memories=None):
                if memories:
                    return {"reply": memories[0]["masked_text"], "action": "respond"}
                return {"reply": "말씀해 주셔서 감사해요.", "action": "respond"}

            responder.respond.side_effect = respond
            memory = ConversationMemory(
                store,
                FixedEmbedding(),
                SQLiteVectorIndex(Path(directory) / "vectors.sqlite3"),
            )
            app = create_app(conversation_settings=settings)
            app.state.conversation_runtime._service = ConversationService(
                store, responder, settings, memory
            )
            listener = socket.socket()
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
            thread = threading.Thread(
                target=server.run, kwargs={"sockets": [listener]}, daemon=True
            )
            thread.start()
            try:
                deadline = time.monotonic() + 10
                while (
                    not server.started
                    and thread.is_alive()
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.02)
                self.assertTrue(server.started)
                result = subprocess.run(
                    [
                        node,
                        str(
                            Path(__file__).resolve().parents[2]
                            / "app/tests/fixtures/conversation-e2e.mjs"
                        ),
                        f"http://127.0.0.1:{port}",
                        str(Path(directory) / "phone.sqlite3"),
                    ],
                    text=True,
                    capture_output=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                self.assertIn('"status":"passed"', result.stdout)
                with store.transaction() as db:
                    all_payloads = [
                        r[0]
                        for r in db.execute(
                            "SELECT user_payload FROM conversation_turns"
                        )
                    ]
                    diaries = [
                        r[0]
                        for r in db.execute("SELECT masked_text FROM diary_entries")
                    ]
                    sources = {
                        rid: json.loads(payload)["entity_refs"][0]["token"]
                        for rid, payload in db.execute(
                            "SELECT request_id, user_payload FROM conversation_turns "
                            "WHERE request_id IN ('work', 'meal')"
                        )
                    }
                self.assertNotEqual(sources["work"], sources["meal"])
                model_memories = responder.respond.call_args.kwargs["memories"]
                self.assertEqual(
                    {m["request_id"] for m in model_memories}, set(sources)
                )
                for memory_row in model_memories:
                    self.assertIn(sources["work"], memory_row["masked_text"])
                    self.assertNotIn(sources["meal"], memory_row["masked_text"])
                self.assertNotIn("합성지우", "".join(all_payloads + diaries))
                self.assertNotIn("합성민수", "".join(all_payloads + diaries))
                self.assertTrue(any("세 개" in text for text in diaries))
            finally:
                server.should_exit = True
                thread.join(timeout=10)
                listener.close()
