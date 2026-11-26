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
                max_message_chars=128,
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
                generated = [
                    json.loads(value)
                    for value in all_payloads
                    if json.loads(value)["request_id"] == "generated-contact"
                ]
                self.assertEqual(len(generated), 1)
                self.assertIn("합성민수", generated[0]["masked_text"])
                self.assertIn("010-0000-1234", generated[0]["masked_text"])
                self.assertIn("new@example.com", generated[0]["masked_text"])
                # Initial masking still removes the source name. Only the
                # explicitly generated output case is allowed to reintroduce it.
                original = [
                    value
                    for value in all_payloads
                    if json.loads(value)["request_id"] != "generated-contact"
                ]
                self.assertNotIn("합성민수", "".join(original + diaries))
                self.assertTrue(any("세 개" in text for text in diaries))
            finally:
                server.should_exit = True
                thread.join(timeout=10)
                listener.close()
