"""현재 세션의 사용자 발언으로 발췌 초안을 만들고 명시적 확정 뒤 저장한다."""

import json
import uuid

from privmask.protocol import (
    PrivacyError,
    canonical_json,
    fingerprint,
    refs_for,
    valid_id,
)

from .controls import rule_for, wrapping_up
from .protocol import fields, revision, turn_request
from .store import timestamp


class DiaryService:
    def __init__(self, store, settings):
        self.store = store
        self.settings = settings
        with store.transaction(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS diary_drafts(
                scope TEXT NOT NULL,session_id TEXT NOT NULL,draft_id TEXT NOT NULL,
                revision INTEGER NOT NULL,status TEXT NOT NULL,source_revision INTEGER NOT NULL,
                sources TEXT NOT NULL,masked_text TEXT NOT NULL,entry_id TEXT,
                PRIMARY KEY(scope,session_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS diary_entries(
                scope TEXT NOT NULL,entry_id TEXT NOT NULL,session_id TEXT NOT NULL,
                draft_id TEXT NOT NULL,masked_text TEXT NOT NULL,sources TEXT NOT NULL,
                created_at TEXT NOT NULL,PRIMARY KEY(scope,entry_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS diary_operations(
                scope TEXT NOT NULL,session_id TEXT NOT NULL,request_id TEXT NOT NULL,
                input_hash TEXT NOT NULL,response TEXT NOT NULL,
                PRIMARY KEY(scope,session_id,request_id))""")

    def execute(self, scope, sid, operation, request):
        valid_id(scope)
        valid_id(sid)
        valid_id(request.get("request_id") if isinstance(request, dict) else None)
        key = fingerprint([operation, request])
        with self.store.transaction(write=True) as db:
            session = self.store.session_row(db, scope, sid)
            self.store.require_memory_epoch(db, scope, session)
            previous = db.execute(
                "SELECT input_hash,response FROM diary_operations WHERE scope=? AND session_id=? AND request_id=?",
                (scope, sid, request["request_id"]),
            ).fetchone()
            if previous:
                if previous["input_hash"] != key:
                    raise PrivacyError("request_id_conflict")
                return json.loads(previous["response"])
            if operation == "draft":
                response = self.create(db, scope, sid, session, request)
            else:
                response = self.change(db, scope, sid, session, operation, request)
            db.execute(
                "INSERT INTO diary_operations VALUES (?,?,?,?,?)",
                (scope, sid, request["request_id"], key, canonical_json(response)),
            )
            return response

    def view(self, scope, sid):
        with self.store.transaction() as db:
            session = self.store.session_row(db, scope, sid)
            self.store.require_memory_epoch(db, scope, session)
            if not db.execute(
                "SELECT 1 FROM diary_drafts WHERE scope=? AND session_id=?",
                (scope, sid),
            ).fetchone():
                raise PrivacyError("diary_draft_not_found")
            return self.result(db, scope, sid)

    def create(self, db, scope, sid, session, request):
        expected = {"request_id", "expected_revision"}
        if "source_request_ids" in request:
            expected.add("source_request_ids")
        fields(request, expected)
        revision(request["expected_revision"])
        if request["expected_revision"] != session["revision"]:
            raise PrivacyError("stale_conversation_revision")
        sources = [
            {
                "request_id": r["request_id"],
                "turn_index": r["turn_index"],
                "text": json.loads(r["user_payload"])["masked_text"],
            }
            for r in db.execute(
                "SELECT request_id,turn_index,user_payload FROM conversation_turns WHERE scope=? AND session_id=? ORDER BY turn_index",
                (scope, sid),
            )
        ]
        selected = request.get("source_request_ids")
        if selected is not None:
            if (
                not isinstance(selected, list)
                or not selected
                or any(not isinstance(x, str) for x in selected)
                or len(set(selected)) != len(selected)
                or not set(selected) <= {r["request_id"] for r in sources}
            ):
                raise PrivacyError("invalid_diary_sources")
            sources = [r for r in sources if r["request_id"] in selected]
        else:
            sources = [
                r
                for r in sources
                if not wrapping_up(r["text"]) and rule_for(r["text"]) is None
            ]
        text = "\n\n".join(r["text"] for r in sources)
        if not text or len(text) > 20000:
            raise PrivacyError("diary_source_limit")
        draft_id = uuid.uuid4().hex
        db.execute(
            "INSERT OR REPLACE INTO diary_drafts VALUES (?,?,?,1,'draft',?,?,?,NULL)",
            (scope, sid, draft_id, session["revision"], canonical_json(sources), text),
        )
        return self.result(db, scope, sid)

    def change(self, db, scope, sid, session, operation, request):
        expected = {"request_id", "draft_id", "expected_draft_revision"}
        fields(
            request,
            expected
            | (
                {"message"}
                if operation == "edit_draft"
                else {"confirmed", "reviewed_source_ids"}
            ),
        )
        valid_id(request["draft_id"])
        revision(request["expected_draft_revision"])
        row = db.execute(
            "SELECT * FROM diary_drafts WHERE scope=? AND session_id=?", (scope, sid)
        ).fetchone()
        if row is None or row["draft_id"] != request["draft_id"]:
            raise PrivacyError("diary_draft_not_found")
        if (
            row["revision"] != request["expected_draft_revision"]
            or row["source_revision"] != session["revision"]
        ):
            raise PrivacyError("stale_diary_revision")
        if row["status"] != "draft":
            raise PrivacyError("diary_already_confirmed")
        if operation == "edit_draft":
            turn_request({"expected_revision": 0, "message": request["message"]}, 20000)
            if request["message"]["request_id"] != request["request_id"]:
                raise PrivacyError("request_id_conflict")
            db.execute(
                "UPDATE diary_drafts SET masked_text=?,revision=revision+1 WHERE scope=? AND session_id=?",
                (request["message"]["masked_text"], scope, sid),
            )
        else:
            sources = json.loads(row["sources"])
            if (
                request["confirmed"] is not True
                or not isinstance(request["reviewed_source_ids"], list)
                or any(not isinstance(x, str) for x in request["reviewed_source_ids"])
                or set(request["reviewed_source_ids"])
                != {s["request_id"] for s in sources}
            ):
                raise PrivacyError("diary_confirmation_required")
            entry_id = uuid.uuid4().hex
            db.execute(
                "INSERT INTO diary_entries VALUES (?,?,?,?,?,?,?)",
                (
                    scope,
                    entry_id,
                    sid,
                    row["draft_id"],
                    row["masked_text"],
                    row["sources"],
                    timestamp(),
                ),
            )
            db.execute(
                "UPDATE diary_drafts SET status='confirmed',entry_id=?,revision=revision+1 WHERE scope=? AND session_id=?",
                (entry_id, scope, sid),
            )
        return self.result(db, scope, sid)

    @staticmethod
    def result(db, scope, sid):
        row = db.execute(
            "SELECT * FROM diary_drafts WHERE scope=? AND session_id=?", (scope, sid)
        ).fetchone()
        return {
            "draft_id": row["draft_id"],
            "draft_revision": row["revision"],
            "source_revision": row["source_revision"],
            "status": row["status"],
            "entry_id": row["entry_id"],
            "masked_text": row["masked_text"],
            "allowed_entity_refs": refs_for(row["masked_text"]),
            "source_request_ids": [r["request_id"] for r in json.loads(row["sources"])],
            "generation_mode": "user_excerpt",
        }
