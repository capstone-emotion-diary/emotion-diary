"""현재 세션의 마스킹된 발언에서 일기를 만들고 검토·확정한다."""

import json
import uuid

from privmask.protocol import (
    PrivacyError,
    canonical_json,
    fingerprint,
    refs_for,
    valid_id,
)

from . import registry
from .controls import narrative_text, rule_for, wrapping_up
from .indexing import preindex_saved_session
from .protocol import fields, revision, turn_request
from .responder import ConversationResponder
from .store import timestamp


class DiaryService:
    def __init__(self, store, settings, memory=None):
        self.store = store
        self.settings = settings
        self.memory = memory
        with store.transaction(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS diary_drafts(
                scope TEXT NOT NULL,session_id TEXT NOT NULL,draft_id TEXT NOT NULL,
                revision INTEGER NOT NULL,status TEXT NOT NULL,source_revision INTEGER NOT NULL,
                sources TEXT NOT NULL,masked_text TEXT NOT NULL,entry_id TEXT,
                PRIMARY KEY(scope,session_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS diary_operations(
                scope TEXT NOT NULL,session_id TEXT NOT NULL,request_id TEXT NOT NULL,
                input_hash TEXT NOT NULL,response TEXT NOT NULL,
                PRIMARY KEY(scope,session_id,request_id))""")
            if "generation_mode" not in {
                r["name"] for r in db.execute("PRAGMA table_info(diary_drafts)")
            }:
                db.execute(
                    "ALTER TABLE diary_drafts ADD COLUMN generation_mode TEXT NOT NULL DEFAULT 'user_excerpt'"
                )

    def execute(self, scope, sid, operation, request):
        response = self._execute(scope, sid, operation, request)
        # Run after the diary transaction commits, including idempotent retries.
        if operation == "confirm_diary" and self.settings.memory_enabled:
            preindex_saved_session(self.store, self.memory, scope, sid)
        return response

    def _execute(self, scope, sid, operation, request):
        valid_id(scope)
        valid_id(sid)
        valid_id(request.get("request_id") if isinstance(request, dict) else None)
        key = fingerprint([operation, request])
        if operation == "generate_diary":
            with self.store.transaction() as db:
                session, previous = self.operation_state(db, scope, sid, request, key)
                if previous:
                    return previous
                sources = self.sources(db, scope, sid, session, request, compose=True)
                prior_draft = self.draft_version(db, scope, sid)
            # The remote call holds no database write lock. Revalidate the
            # source and draft snapshots before publishing its result.
            generated = ConversationResponder(self.settings).compose_diary(sources)
        with self.store.transaction(write=True) as db:
            session, previous = self.operation_state(db, scope, sid, request, key)
            if previous:
                return previous
            if operation == "generate_diary":
                if (
                    self.sources(db, scope, sid, session, request, compose=True)
                    != sources
                    or self.draft_version(db, scope, sid) != prior_draft
                ):
                    raise PrivacyError("stale_diary_revision")
                response = self.save_draft(
                    db, scope, sid, session, sources, generated, "ai_diary"
                )
            elif operation == "draft":
                sources = self.sources(db, scope, sid, session, request)
                response = self.save_draft(
                    db,
                    scope,
                    sid,
                    session,
                    sources,
                    "\n\n".join(s["text"] for s in sources),
                    "user_excerpt",
                )
            else:
                response = self.change(db, scope, sid, session, operation, request)
            db.execute(
                "INSERT INTO diary_operations VALUES (?,?,?,?,?)",
                (scope, sid, request["request_id"], key, canonical_json(response)),
            )
            return response

    def operation_state(self, db, scope, sid, request, key):
        session = self.store.session_row(db, scope, sid)
        if session["status"] != "closed":
            self.store.require_memory_epoch(db, scope, session)
        previous = db.execute(
            "SELECT input_hash,response FROM diary_operations WHERE scope=? AND session_id=? AND request_id=?",
            (scope, sid, request["request_id"]),
        ).fetchone()
        if not previous:
            return session, None
        if previous["input_hash"] != key:
            raise PrivacyError("request_id_conflict")
        response = json.loads(previous["response"])
        if (
            response is None
            or self.result(db, scope, sid)["draft_id"] != response["draft_id"]
        ):
            raise PrivacyError("stale_diary_revision")
        return session, response

    @staticmethod
    def draft_version(db, scope, sid):
        row = db.execute(
            "SELECT draft_id,revision FROM diary_drafts WHERE scope=? AND session_id=?",
            (scope, sid),
        ).fetchone()
        return tuple(row) if row else None

    def view(self, scope, sid, *, with_sources=False):
        with self.store.transaction() as db:
            session = self.store.session_row(db, scope, sid)
            if session["status"] != "closed":
                self.store.require_memory_epoch(db, scope, session)
            if not db.execute(
                "SELECT 1 FROM diary_drafts WHERE scope=? AND session_id=?",
                (scope, sid),
            ).fetchone():
                raise PrivacyError("diary_draft_not_found")
            result = self.result(db, scope, sid)
            if not with_sources:
                return result
            if result["source_revision"] != session["revision"]:
                raise PrivacyError("stale_diary_revision")
            row = db.execute(
                "SELECT sources FROM diary_drafts WHERE scope=? AND session_id=?",
                (scope, sid),
            ).fetchone()
            return {
                "draft_id": result["draft_id"],
                "sources": [
                    {"request_id": item["request_id"], "masked_text": item["text"]}
                    for item in json.loads(row["sources"])
                ],
            }

    def sources(self, db, scope, sid, session, request, *, compose=False):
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
                "memory_revision": r["memory_revision"],
                "text": json.loads(r["user_payload"])["masked_text"],
            }
            for r in db.execute(
                """SELECT t.request_id,t.turn_index,COALESCE(a.payload,t.user_payload) AS user_payload,
                COALESCE(a.revision,0) AS memory_revision FROM conversation_turns t
                LEFT JOIN memory_amendments a ON a.scope=t.scope AND a.session_id=t.session_id
                AND a.source_request_id=t.request_id
                WHERE t.scope=? AND t.session_id=? AND COALESCE(a.deleted,0)=0 ORDER BY t.turn_index""",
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
        elif not compose:
            sources = [
                r
                for r in sources
                if rule_for(r["text"]) is None and not wrapping_up(r["text"])
            ]
        if compose:
            sources = [
                {**r, "text": text}
                for r in sources
                if (text := narrative_text(r["text"]))
            ]
        if not sources or (
            not compose and len("\n\n".join(r["text"] for r in sources)) > 20000
        ):
            raise PrivacyError("diary_source_limit")
        return sources

    def save_draft(self, db, scope, sid, session, sources, text, mode):
        draft_id = uuid.uuid4().hex
        db.execute(
            """INSERT OR REPLACE INTO diary_drafts
            (scope,session_id,draft_id,revision,status,source_revision,sources,masked_text,entry_id,generation_mode)
            VALUES (?,?,?,1,'draft',?,?,?,NULL,?)""",
            (
                scope,
                sid,
                draft_id,
                session["revision"],
                canonical_json(sources),
                text,
                mode,
            ),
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
        self.check_sources(db, scope, sid, row)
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
                "INSERT INTO diary_entries (scope,entry_id,session_id,draft_id,masked_text,sources,created_at,memory_versions,conversation_revision) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    scope,
                    entry_id,
                    sid,
                    row["draft_id"],
                    row["masked_text"],
                    row["sources"],
                    timestamp(),
                    canonical_json(
                        {
                            r["source_request_id"]: r["revision"]
                            for r in db.execute(
                                "SELECT source_request_id,revision FROM memory_amendments WHERE scope=? AND session_id=?",
                                (scope, sid),
                            )
                        }
                    ),
                    session["revision"],
                ),
            )
            if session["status"] == "closed":
                registry.advance(db, scope, session["registry_id"])
                db.execute(
                    """INSERT INTO memory_epochs VALUES (?,?,1)
                    ON CONFLICT(scope,registry_id) DO UPDATE SET epoch=epoch+1""",
                    (scope, session["registry_id"]),
                )
            db.execute(
                "UPDATE diary_drafts SET status='confirmed',entry_id=?,revision=revision+1 WHERE scope=? AND session_id=?",
                (entry_id, scope, sid),
            )
        return self.result(db, scope, sid)

    @staticmethod
    def check_sources(db, scope, sid, row):
        current = {
            r["source_request_id"]: r["revision"]
            for r in db.execute(
                "SELECT source_request_id,revision FROM memory_amendments WHERE scope=? AND session_id=?",
                (scope, sid),
            )
        }
        if any(
            current.get(src["request_id"], 0) != src.get("memory_revision", 0)
            for src in json.loads(row["sources"])
        ):
            raise PrivacyError("stale_diary_revision")

    @staticmethod
    def result(db, scope, sid):
        row = db.execute(
            "SELECT * FROM diary_drafts WHERE scope=? AND session_id=?", (scope, sid)
        ).fetchone()
        DiaryService.check_sources(db, scope, sid, row)
        return {
            "draft_id": row["draft_id"],
            "draft_revision": row["revision"],
            "source_revision": row["source_revision"],
            "status": row["status"],
            "entry_id": row["entry_id"],
            "masked_text": row["masked_text"],
            "allowed_entity_refs": refs_for(row["masked_text"]),
            "source_request_ids": [r["request_id"] for r in json.loads(row["sources"])],
            "generation_mode": row["generation_mode"],
        }
