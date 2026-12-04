"""Confirmed diary archive roundtrips across signed-in sessions."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from test_conversation_memory import TestEmbedder, payload

from conversation.config import ConversationSettings
from conversation.memory import ConversationMemory, SQLiteVectorIndex
from conversation.service import ConversationService
from conversation.store import ConversationStore
from main import create_app
from privmask.protocol import PrivacyError


class DiaryArchiveTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        base = Path(work.name)
        settings = ConversationSettings(
            database=base / "conversations.sqlite3",
            server_token="legacy-service-token",
            scope="demo",
            memory_enabled=True,
        )
        self.store = ConversationStore(settings.database)
        self.index = SQLiteVectorIndex(base / "vectors.sqlite3")
        self.memory = ConversationMemory(self.store, TestEmbedder(), self.index)
        model = Mock()
        model.respond.return_value = {
            "reply": "이야기해 주셔서 감사해요.",
            "action": "respond",
        }
        self.service = ConversationService(self.store, model, settings, self.memory)
        app = create_app(conversation_settings=settings)
        runtime = app.state.conversation_runtime
        runtime._service = self.service
        self.scope = "account_" + "1" * 32
        outsider = "account_" + "2" * 32
        subjects = {
            "Bearer owner-session": self.scope,
            "Bearer owner-other-device": self.scope,
            "Bearer outsider-session": outsider,
        }

        def authenticate(header):
            if header not in subjects:
                raise PrivacyError("unauthorized")
            return subjects[header]

        # JWT verification has its own tests. Exercise account isolation on every archive route.
        runtime.accounts = Mock()
        runtime.accounts.scope.side_effect = authenticate
        self.http = TestClient(app)
        self.addCleanup(self.http.close)
        self.owner = {"Authorization": "Bearer owner-session"}
        self.registry = "phone-registry"

    def _post(self, path, body):
        response = self.http.post(path, json=body, headers=self.owner)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _save(self, session, key):
        draft = self._post(
            f"{session}/diary-draft",
            {"request_id": f"{key}-draft", "expected_revision": 1},
        )
        confirm = {
            "request_id": f"{key}-confirm",
            "draft_id": draft["draft_id"],
            "expected_draft_revision": draft["draft_revision"],
            "confirmed": True,
            "reviewed_source_ids": draft["source_request_ids"],
        }
        return self._post(f"{session}/diary-draft/confirm", confirm), confirm

    def _seed(self):
        sid = self._post(
            "/v1/conversations",
            {"request_id": "session", "registry_id": self.registry},
        )["session_id"]
        session = f"/v1/conversations/{sid}"
        self._post(
            f"{session}/turns",
            {
                "expected_revision": 0,
                "message": payload("오늘 [PERSON_001]과 발표했다.", "turn"),
            },
        )
        record, confirmation = self._save(session, "original")
        self._post(f"{session}/close", {"request_id": "close", "expected_revision": 1})
        return sid, session, record, confirmation

    def test_explicit_diary_mood_can_be_set_changed_and_cleared_by_its_owner(self):
        _, _, saved, _ = self._seed()
        path = f"/v1/diaries/{saved['entry_id']}"
        self.assertIsNone(self.http.get(path, headers=self.owner).json()["mood"])
        request = {
            "request_id": "mood-1",
            "expected_revision": 1,
            "mood": {"score": 4, "label": "평온"},
        }
        for invalid in [
            {"score": 0, "label": "평온"},
            {"score": True, "label": "기쁨"},
            {"score": 4, "label": "inferred"},
        ]:
            self.assertEqual(
                self.http.patch(
                    path, json={**request, "mood": invalid}, headers=self.owner
                ).status_code,
                422,
            )
        self.assertEqual(
            self.http.patch(
                path, json=request, headers={"Authorization": "Bearer outsider-session"}
            ).status_code,
            404,
        )
        for _ in range(2):
            result = self.http.patch(path, json=request, headers=self.owner)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["revision"], 2)
            self.assertEqual(result.json()["mood"], request["mood"])
        self.assertEqual(
            self.http.get("/v1/diaries", headers=self.owner).json()["entries"][0][
                "mood"
            ],
            request["mood"],
        )
        self.assertEqual(
            self.http.patch(
                path,
                json={**request, "request_id": "stale", "mood": None},
                headers=self.owner,
            ).status_code,
            409,
        )
        result = self.http.patch(
            path,
            json={"request_id": "clear", "expected_revision": 2, "mood": None},
            headers=self.owner,
        )
        self.assertEqual(result.status_code, 200)
        self.assertIsNone(result.json()["mood"])
        self.assertEqual(
            self.http.get(path, headers=self.owner).json()["masked_text"],
            saved["masked_text"],
        )

    def test_archive_uses_account_scope_and_origin_registry_for_edits(self):
        sid, session, saved, confirmation = self._seed()
        path = f"/v1/diaries/{saved['entry_id']}"
        outsider = {"Authorization": "Bearer outsider-session"}
        other_device = {"Authorization": "Bearer owner-other-device"}
        self.assertEqual(self.http.get(path).status_code, 401)
        self.assertEqual(
            self.http.get("/v1/diaries", headers=outsider).json(), {"entries": []}
        )
        for method in ("GET", "PATCH", "DELETE"):
            request = {"request_id": "foreign", "expected_revision": 1}
            if method == "PATCH":
                request.update(registry_id=self.registry, title=payload("외부 수정"))
            args = {} if method == "GET" else {"json": request}
            response = self.http.request(method, path, headers=outsider, **args)
            self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(
            self.http.get(
                path, headers={"Authorization": "Bearer legacy-service-token"}
            ).status_code,
            404,
        )
        listed = self.http.get("/v1/diaries", headers=other_device).json()["entries"]
        first = self.http.get(path, headers=self.owner)
        self.assertEqual(first.headers["Cache-Control"], "no-store")
        self.assertEqual(listed, [first.json()])
        original = listed[0]
        self.assertEqual(original["status"], "confirmed")
        self.assertEqual(original["revision"], 1)
        self.assertEqual(original["registry_id"], self.registry)
        self.assertEqual(original["session_id"], sid)
        self.assertIsNone(original["masked_title"])
        session_state, _ = self.store.snapshot(self.scope, sid)
        self.assertEqual(original["started_at"], session_state["created_at"])

        request = {
            "request_id": "edit",
            "expected_revision": 1,
            "registry_id": self.registry,
            "title": payload("[PERSON_001]과 함께한 하루", "title-edit"),
            "message": payload("오늘 [PERSON_001]과 발표 자료를 펼쳤다.", "body-edit"),
        }
        wrong_registry = self.http.patch(
            path,
            headers=other_device,
            json={**request, "registry_id": "replacement-phone"},
        )
        self.assertEqual(wrong_registry.status_code, 409)
        self.assertEqual(wrong_registry.json()["error"], "diary_registry_mismatch")
        unsafe = self.http.patch(
            path,
            headers=self.owner,
            json={**request, "title": payload("연락처는 synthetic@example.test")},
        )
        self.assertEqual(unsafe.status_code, 422)
        self.assertEqual(unsafe.json()["error"], "unmasked_contact")

        initial_sources = self.store.memory_sources(self.scope, self.registry)
        old_vector_ids = set(self.memory.chunks(initial_sources))
        self.assertTrue(self.index.get(TestEmbedder.identity, old_vector_ids))
        epoch = self.store.snapshot(self.scope, sid)[0]["memory_epoch"]
        patched = self.http.patch(path, headers=self.owner, json=request)
        self.assertEqual(patched.status_code, 200, patched.text)
        record = patched.json()
        self.assertEqual(record["revision"], 2)
        self.assertEqual(record["status"], "confirmed")
        self.assertEqual(record["masked_title"], request["title"]["masked_text"])
        self.assertEqual(record["masked_text"], request["message"]["masked_text"])
        self.assertEqual(record["source_request_ids"], saved["source_request_ids"])
        self.assertEqual(
            record["allowed_entity_refs"], request["message"]["entity_refs"]
        )
        self.assertEqual(self.http.get(path, headers=other_device).json(), record)
        self.assertEqual(
            self.http.patch(path, headers=self.owner, json=request).json(), record
        )
        stale_revision = self.http.patch(
            path, headers=self.owner, json={**request, "request_id": "different-edit"}
        )
        self.assertEqual(stale_revision.status_code, 409)
        self.assertEqual(stale_revision.json()["error"], "stale_diary_revision")
        conflict = self.http.patch(
            path, headers=self.owner, json={**request, "title": None}
        )
        self.assertEqual(conflict.json()["error"], "request_id_conflict")
        legacy = self.http.get(f"{session}/diary-draft", headers=self.owner).json()
        self.assertEqual(legacy["masked_text"], record["masked_text"])
        prior_confirmation = self.http.post(
            f"{session}/diary-draft/confirm", headers=self.owner, json=confirmation
        )
        self.assertEqual(prior_confirmation.json()["error"], "stale_diary_revision")
        self.assertFalse(self.index.get(TestEmbedder.identity, old_vector_ids))
        sources = self.store.memory_sources(self.scope, self.registry)
        self.assertNotEqual(sources, initial_sources)
        self.assertEqual(sources[0]["masked_text"], record["masked_text"])
        self.assertEqual(sources[0]["request_id"], record["entry_id"])
        with self.store.transaction() as db:
            self.assertGreater(self.store.epoch(db, self.scope, self.registry), epoch)

    def test_regenerate_stale_entry_review_edit_retry_and_reopen(self):
        _, session, original, _ = self._seed()
        corrected = "발표는 목요일이었다."
        self._post(
            session + "/memory/amendments",
            {
                "request_id": "correct-date",
                "source_request_id": "turn",
                "expected_memory_revision": 0,
                "message": payload(corrected, "correct-date"),
            },
        )
        archive = "/v1/diaries"
        self.assertEqual(
            self.http.get(archive, headers=self.owner).json()["entries"][0]["status"],
            "stale",
        )
        generate = {"request_id": "regenerate", "expected_revision": 1}
        with patch(
            "conversation.diary.ConversationResponder.compose_diary",
            return_value=corrected,
        ) as model:
            draft = self._post(session + "/diary-generate", generate)
            self.assertEqual(self._post(session + "/diary-generate", generate), draft)
            self.assertEqual(model.call_count, 1)
            self.assertEqual(model.call_args.args[0][0]["text"], corrected)
        evidence = self.http.get(
            session + "/diary-draft/sources", headers=self.owner
        ).json()
        self.assertEqual(
            evidence["sources"], [{"request_id": "turn", "masked_text": corrected}]
        )
        body = "목요일에 [PERSON_001]과 발표했다."
        edit = {
            "request_id": "revision",
            "draft_id": draft["draft_id"],
            "expected_draft_revision": draft["draft_revision"],
            "message": payload(body, "revision"),
        }
        changed = self.http.patch(
            session + "/diary-draft", headers=self.owner, json=edit
        )
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(
            self.http.patch(
                session + "/diary-draft", headers=self.owner, json=edit
            ).json(),
            changed.json(),
        )
        confirm = {
            "request_id": "confirm-again",
            "draft_id": draft["draft_id"],
            "expected_draft_revision": changed.json()["draft_revision"],
            "confirmed": True,
            "reviewed_source_ids": [item["request_id"] for item in evidence["sources"]],
        }
        restored = self._post(session + "/diary-draft/confirm", confirm)
        self.assertEqual(
            self._post(session + "/diary-draft/confirm", confirm), restored
        )
        self.assertNotEqual(original["entry_id"], restored["entry_id"])
        latest = self.http.get(archive, headers=self.owner).json()["entries"]
        self.assertEqual(
            [(row["entry_id"], row["status"]) for row in latest],
            [(restored["entry_id"], "confirmed")],
        )
        self.assertEqual(
            self.http.get(
                archive + "/" + restored["entry_id"], headers=self.owner
            ).json()["masked_text"],
            body,
        )

    def test_stale_sources_stay_stale_and_deletion_never_revives_prior_snapshots(self):
        sid, session, old_entry, _ = self._seed()
        old_path = f"/v1/diaries/{old_entry['entry_id']}"
        self._post(
            f"{session}/memory/amendments",
            {
                "request_id": "correct",
                "source_request_id": "turn",
                "expected_memory_revision": 0,
                "message": payload("발표는 내일 한다고 정정했다.", "correct"),
            },
        )
        self.assertEqual(
            self.http.get(old_path, headers=self.owner).json()["status"], "stale"
        )
        edit = self.http.patch(
            old_path,
            headers=self.owner,
            json={
                "request_id": "stale-title",
                "expected_revision": 1,
                "registry_id": self.registry,
                "title": payload("다시 정리할 기록"),
            },
        )
        self.assertEqual(edit.status_code, 200, edit.text)
        self.assertEqual(edit.json()["status"], "stale")
        self.assertEqual(self.store.memory_sources(self.scope, self.registry), [])
        latest, latest_confirm = self._save(session, "new")
        new_id = latest["entry_id"]
        self.assertNotEqual(new_id, old_entry["entry_id"])
        self.assertEqual(self.http.get(old_path, headers=self.owner).status_code, 404)
        self.assertEqual(
            [
                item["entry_id"]
                for item in self.http.get("/v1/diaries", headers=self.owner).json()[
                    "entries"
                ]
            ],
            [new_id],
        )

        path = f"/v1/diaries/{new_id}"
        delete_request = {"request_id": "delete", "expected_revision": 1}
        another_device = {"Authorization": "Bearer owner-other-device"}
        chunks = set(
            self.memory.chunks(self.store.memory_sources(self.scope, self.registry))
        )
        self.assertTrue(self.index.get(TestEmbedder.identity, chunks))
        with patch.object(self.memory, "delete_ids", side_effect=OSError):
            response = self.http.request(
                "DELETE", path, headers=another_device, json=delete_request
            )
            self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(self.index.get(TestEmbedder.identity, chunks))
        self.assertEqual(self.store.memory_sources(self.scope, self.registry), [])
        self.assertEqual(
            self.http.get("/v1/diaries", headers=self.owner).json(), {"entries": []}
        )
        self.assertEqual(
            self.http.get(f"{session}/diary-draft", headers=self.owner).json()["error"],
            "diary_draft_not_found",
        )
        retry = self.http.request(
            "DELETE", path, headers=another_device, json=delete_request
        )
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertEqual(retry.json(), {"entry_id": new_id, "deleted": True})
        self.assertFalse(self.index.get(TestEmbedder.identity, chunks))
        self.assertEqual(self.store.snapshot(self.scope, sid)[0]["memory_excluded"], 1)
        legacy_retry = self.http.post(
            f"{session}/diary-draft/confirm", headers=self.owner, json=latest_confirm
        )
        self.assertEqual(legacy_retry.json()["error"], "stale_diary_revision")
