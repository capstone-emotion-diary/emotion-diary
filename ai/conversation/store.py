"""사용자·세션 범위의 SQLite 저장과 짧은 트랜잭션."""

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from privmask.protocol import (
    PrivacyError,
    canonical_json,
    fingerprint,
    tokens_in,
    valid_id,
)

from . import registry
from .evidence import diary_units, recallable_text


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def diary_source_current(entry, amendments):
    if entry["conversation_revision"] != entry["current_conversation_revision"]:
        return False
    versions = json.loads(entry["memory_versions"])
    return all(
        amendments.get((entry["session_id"], source["request_id"]), 0)
        == versions.get(source["request_id"], 0)
        for source in json.loads(entry["sources"])
    )


def diary_source_id(scope, registry_id, entry):
    return fingerprint(
        [scope, registry_id, entry["session_id"], "diary", entry["entry_id"]]
    )


class ConversationStore:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.transaction(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS conversations(
                scope TEXT NOT NULL, session_id TEXT NOT NULL,
                creation_request_id TEXT NOT NULL, creation_response TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('active','closed')),
                revision INTEGER NOT NULL DEFAULT 0 CHECK(revision >= 0),
                close_request_id TEXT, close_input_hash TEXT, close_response TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL, closed_at TEXT,
                PRIMARY KEY(scope,session_id), UNIQUE(scope,creation_request_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS conversation_turns(
                scope TEXT NOT NULL, session_id TEXT NOT NULL,
                request_id TEXT NOT NULL, input_hash TEXT NOT NULL,
                turn_index INTEGER NOT NULL, user_payload TEXT NOT NULL,
                assistant_text TEXT NOT NULL, assistant_action TEXT NOT NULL,
                response TEXT NOT NULL, model_id TEXT NOT NULL,
                prompt_version TEXT NOT NULL, created_at TEXT NOT NULL,
                PRIMARY KEY(scope,session_id,request_id),
                UNIQUE(scope,session_id,turn_index),
                FOREIGN KEY(scope,session_id) REFERENCES conversations(scope,session_id))""")
            # 외부 호출 전에 기록해 재시작·저장 실패 후의 무조건 재호출도 막는다.
            db.execute("""CREATE TABLE IF NOT EXISTS conversation_generations(
                scope TEXT NOT NULL, session_id TEXT NOT NULL,
                request_id TEXT NOT NULL, input_hash TEXT NOT NULL,
                request_body TEXT NOT NULL, attempt INTEGER NOT NULL,
                started_at TEXT NOT NULL,
                PRIMARY KEY(scope,session_id),
                FOREIGN KEY(scope,session_id) REFERENCES conversations(scope,session_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS conversation_style_changes(
                scope TEXT NOT NULL, session_id TEXT NOT NULL, request_id TEXT NOT NULL,
                input_hash TEXT NOT NULL, PRIMARY KEY(scope,session_id,request_id),
                FOREIGN KEY(scope,session_id) REFERENCES conversations(scope,session_id))""")

            columns = {r[1] for r in db.execute("PRAGMA table_info(conversations)")}
            for name, definition in {
                "registry_id": "TEXT NOT NULL DEFAULT ''",
                "memory_epoch": "INTEGER NOT NULL DEFAULT 0",
                "memory_excluded": "INTEGER NOT NULL DEFAULT 0",
                # 세션의 대화 방식. 이 열이 없던 기존 세션은 guided로 읽는다.
                "style": "TEXT NOT NULL DEFAULT 'guided'",
                # Preserve the original create request for idempotent retries after a switch.
                "creation_style": "TEXT",
            }.items():
                if name not in columns:
                    db.execute(
                        f"ALTER TABLE conversations ADD COLUMN {name} {definition}"
                    )
            db.execute("""CREATE TABLE IF NOT EXISTS memory_epochs(
                scope TEXT NOT NULL,registry_id TEXT NOT NULL,epoch INTEGER NOT NULL,
                PRIMARY KEY(scope,registry_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS memory_amendments(
                scope TEXT NOT NULL,session_id TEXT NOT NULL,source_request_id TEXT NOT NULL,
                revision INTEGER NOT NULL,payload TEXT,deleted INTEGER NOT NULL,
                PRIMARY KEY(scope,session_id,source_request_id),
                FOREIGN KEY(scope,session_id,source_request_id)
                REFERENCES conversation_turns(scope,session_id,request_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS memory_amendment_operations(
                scope TEXT NOT NULL,session_id TEXT NOT NULL,request_id TEXT NOT NULL,
                input_hash TEXT NOT NULL,response TEXT NOT NULL,
                PRIMARY KEY(scope,session_id,request_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS diary_entries(
                scope TEXT NOT NULL,entry_id TEXT NOT NULL,session_id TEXT NOT NULL,
                draft_id TEXT NOT NULL,masked_text TEXT NOT NULL,sources TEXT NOT NULL,
                created_at TEXT NOT NULL,PRIMARY KEY(scope,entry_id))""")
            diary_columns = {
                r[1] for r in db.execute("PRAGMA table_info(diary_entries)")
            }
            if "memory_versions" not in diary_columns:
                db.execute(
                    "ALTER TABLE diary_entries ADD COLUMN memory_versions TEXT NOT NULL DEFAULT '{}'"
                )
            if "conversation_revision" not in diary_columns:
                db.execute(
                    "ALTER TABLE diary_entries ADD COLUMN conversation_revision INTEGER NOT NULL DEFAULT -1"
                )
                if db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='diary_drafts'"
                ).fetchone():
                    db.execute("""UPDATE diary_entries SET conversation_revision=COALESCE((
                        SELECT source_revision FROM diary_drafts d WHERE d.scope=diary_entries.scope
                        AND d.session_id=diary_entries.session_id AND d.draft_id=diary_entries.draft_id
                    ),-1)""")
            for name, definition in {
                "masked_title": "TEXT",
                "mood_score": "INTEGER",
                "mood_label": "TEXT",
                "archive_revision": "INTEGER NOT NULL DEFAULT 1",
                "archive_updated_at": "TEXT",
            }.items():
                if name not in diary_columns:
                    db.execute(
                        f"ALTER TABLE diary_entries ADD COLUMN {name} {definition}"
                    )
            db.execute("""CREATE INDEX IF NOT EXISTS diary_entries_session_latest
                ON diary_entries(scope,session_id,created_at DESC,entry_id DESC)""")
            db.execute("""CREATE TABLE IF NOT EXISTS diary_archive_operations(
                scope TEXT NOT NULL,entry_id TEXT NOT NULL,request_id TEXT NOT NULL,
                input_hash TEXT NOT NULL,session_id TEXT NOT NULL,result_revision INTEGER,
                PRIMARY KEY(scope,entry_id,request_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS memory_cleanup(
                scope TEXT NOT NULL,session_id TEXT NOT NULL,request_id TEXT NOT NULL,
                chunk_id TEXT NOT NULL,PRIMARY KEY(scope,session_id,request_id,chunk_id))""")
            registry.initialize(db)

    def catalog_state(self, scope, registry_id):
        with self.transaction() as db:
            row = db.execute(
                "SELECT version FROM memory_catalog_versions WHERE scope=? AND registry_id=?",
                (scope, registry_id),
            ).fetchone()
            return row[0] if row else 0, registry.rules(db, scope, registry_id)

    @contextmanager
    def transaction(self, write=False):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    @staticmethod
    def session_row(db, scope, session_id):
        row = db.execute(
            "SELECT * FROM conversations WHERE scope=? AND session_id=?",
            (scope, session_id),
        ).fetchone()
        if not row:
            raise PrivacyError("conversation_not_found")
        return dict(row)

    def create(self, scope, request_id, registry_id="", style="guided"):
        with self.transaction(write=True) as db:
            existing = db.execute(
                "SELECT creation_response,registry_id,COALESCE(creation_style,style) "
                "FROM conversations WHERE scope=? AND creation_request_id=?",
                (scope, request_id),
            ).fetchone()
            if existing:
                if existing[1] != registry_id or existing[2] != style:
                    raise PrivacyError("request_id_conflict")
                return json.loads(existing[0])
            session_id = uuid.uuid4().hex
            response = {"session_id": session_id, "status": "active", "revision": 0}
            now = timestamp()
            db.execute(
                """INSERT INTO conversations(scope,session_id,creation_request_id,
                creation_response,status,revision,created_at,updated_at)
                VALUES (?,?,?,?,'active',0,?,?)""",
                (scope, session_id, request_id, canonical_json(response), now, now),
            )
            db.execute(
                "UPDATE conversations SET registry_id=?,memory_epoch=?,style=? WHERE scope=? AND session_id=?",
                (
                    registry_id,
                    self.epoch(db, scope, registry_id),
                    style,
                    scope,
                    session_id,
                ),
            )
            return response

    def change_style(self, scope, session_id, request, key):
        style = request["style"]
        revision = request["expected_revision"]
        with self.transaction(write=True) as db:
            session = self.session_row(db, scope, session_id)
            if session["status"] != "active":
                raise PrivacyError("conversation_closed")
            prior = db.execute(
                "SELECT input_hash FROM conversation_style_changes WHERE scope=? AND session_id=? AND request_id=?",
                (scope, session_id, request["request_id"]),
            ).fetchone()
            if prior:
                if prior["input_hash"] != key:
                    raise PrivacyError("request_id_conflict")
                if session["style"] != style:
                    raise PrivacyError("stale_conversation_style")
            else:
                if session["revision"] != revision:
                    raise PrivacyError("stale_conversation_revision")
                if session["style"] != request["expected_style"]:
                    raise PrivacyError("stale_conversation_style")
                if db.execute(
                    "SELECT 1 FROM conversation_generations WHERE scope=? AND session_id=?",
                    (scope, session_id),
                ).fetchone():
                    raise PrivacyError("conversation_busy")
                db.execute(
                    "UPDATE conversations SET creation_style=COALESCE(creation_style,style),style=?,updated_at=? "
                    "WHERE scope=? AND session_id=?",
                    (style, timestamp(), scope, session_id),
                )
                db.execute(
                    "INSERT INTO conversation_style_changes VALUES (?,?,?,?)",
                    (scope, session_id, request["request_id"], key),
                )
            return {"session_id": session_id, "style": style, "revision": revision}

    @staticmethod
    def epoch(db, scope, registry_id):
        row = db.execute(
            "SELECT epoch FROM memory_epochs WHERE scope=? AND registry_id=?",
            (scope, registry_id),
        ).fetchone()
        return row[0] if row else 0

    def check_memory_epoch(self, scope, session):
        if session["registry_id"]:
            with self.transaction() as db:
                self.require_memory_epoch(db, scope, session)

    def require_memory_epoch(self, db, scope, session):
        if session["registry_id"] and session["memory_epoch"] != self.epoch(
            db, scope, session["registry_id"]
        ):
            raise PrivacyError("conversation_memory_changed_start_new_session")

    def memory_sources(
        self, scope, registry_id, *, include_excluded=False, indexing_session_id=None
    ):
        if not registry_id:
            return []
        with self.transaction() as db:
            rows = db.execute(
                """SELECT t.session_id,t.request_id,COALESCE(a.payload,t.user_payload) AS user_payload,
                t.created_at,t.turn_index,COALESCE(a.revision,0) AS memory_revision
                FROM conversation_turns t JOIN conversations c
                ON t.scope=c.scope AND t.session_id=c.session_id
                LEFT JOIN memory_amendments a ON a.scope=t.scope AND a.session_id=t.session_id
                AND a.source_request_id=t.request_id
                WHERE c.scope=? AND c.registry_id=? AND (c.status='closed' OR c.session_id=?)
                AND (? IS NULL OR c.session_id=?)
                AND COALESCE(a.deleted,0)=0
                AND (?=1 OR c.memory_excluded=0) ORDER BY t.created_at,t.request_id""",
                (
                    scope,
                    registry_id,
                    indexing_session_id,
                    indexing_session_id,
                    indexing_session_id,
                    int(include_excluded),
                ),
            ).fetchall()
            diaries = db.execute(
                """SELECT d.*,c.revision AS current_conversation_revision FROM diary_entries d JOIN conversations c
                ON d.scope=c.scope AND d.session_id=c.session_id
                WHERE c.scope=? AND c.registry_id=? AND (c.status='closed' OR c.session_id=?)
                AND (? IS NULL OR c.session_id=?)
                AND (?=1 OR c.memory_excluded=0)
                ORDER BY d.created_at DESC,d.entry_id DESC""",
                (
                    scope,
                    registry_id,
                    indexing_session_id,
                    indexing_session_id,
                    indexing_session_id,
                    int(include_excluded),
                ),
            ).fetchall()
            amendments = {
                (r["session_id"], r["source_request_id"]): r["revision"]
                for r in db.execute(
                    "SELECT * FROM memory_amendments WHERE scope=?", (scope,)
                )
            }
        from .context import people

        result, contexts, diary_sessions = [], {}, set()
        for entry in diaries:
            sid = entry["session_id"]
            if sid in diary_sessions:
                continue
            # The latest reviewed diary replaces its session's raw memory, including
            # omitted utterances. An amendment invalidates it without reviving an
            # older diary or recalling a deleted fact.
            diary_sessions.add(sid)
            if not diary_source_current(entry, amendments):
                continue
            text = entry["masked_text"]
            parent = diary_source_id(scope, registry_id, entry)
            for unit_id, excerpt in diary_units(parent, text):
                result.append(
                    {
                        "source_id": unit_id,
                        "source_kind": "confirmed_diary",
                        "session_id": sid,
                        "request_id": entry["entry_id"],
                        "recorded_at": entry["created_at"],
                        "masked_text": excerpt,
                        "turn_index": -1,
                        "memory_revision": entry["archive_revision"],
                        "context_people": sorted(people(excerpt)),
                        "required_tokens": sorted(tokens_in(text)),
                    }
                )
        for r in rows:
            if r["session_id"] in diary_sessions:
                continue
            text = recallable_text(json.loads(r["user_payload"])["masked_text"])
            if not text:
                # A recall question alone cannot establish the event it asks about.
                continue
            explicit = people(text)
            if len(explicit) == 1:
                contexts[r["session_id"]] = explicit
            result.append(
                {
                    "source_id": fingerprint(
                        [scope, registry_id, r["session_id"], r["request_id"]]
                        + ([r["memory_revision"]] if r["memory_revision"] else [])
                    ),
                    "source_kind": "conversation_turn",
                    "session_id": r["session_id"],
                    "request_id": r["request_id"],
                    "recorded_at": r["created_at"],
                    "masked_text": text,
                    "turn_index": r["turn_index"],
                    "memory_revision": r["memory_revision"],
                    "context_people": sorted(
                        explicit or contexts.get(r["session_id"], set())
                    ),
                }
            )
        return result

    def memory_details(self, scope, session_id, turn_id=None):
        with self.transaction() as db:
            session = self.session_row(db, scope, session_id)
            if turn_id is None:
                rows = db.execute(
                    """SELECT t.request_id,COALESCE(a.payload,t.user_payload) AS payload,
                              COALESCE(a.revision,0) AS revision, COALESCE(a.deleted,0) AS deleted
                       FROM conversation_turns t LEFT JOIN memory_amendments a
                       ON a.scope=t.scope AND a.session_id=t.session_id AND a.source_request_id=t.request_id
                       WHERE t.scope=? AND t.session_id=? ORDER BY t.turn_index""",
                    (scope, session_id),
                )
                return {
                    "session_id": session_id,
                    "closed": session["status"] == "closed",
                    "excluded": bool(session["memory_excluded"]),
                    "turns": [
                        {
                            "request_id": r["request_id"],
                            "revision": r["revision"],
                            "masked_text": json.loads(r["payload"])["masked_text"],
                        }
                        for r in rows
                        if not r["deleted"]
                    ],
                }
            row = db.execute(
                "SELECT response FROM conversation_turns WHERE scope=? AND session_id=? AND request_id=?",
                (scope, session_id, valid_id(turn_id)),
            ).fetchone()
            if row is None:
                raise PrivacyError("memory_source_not_found")
            selected = json.loads(row["response"]).get("memory", {}).get("sources", [])
            registry_id = session["registry_id"]
        # Re-resolve candidates against the live eligible records. Old replies cannot reveal
        # material that was removed, superseded or excluded after that response.
        available = (
            {r["source_id"]: r for r in self.memory_sources(scope, registry_id)}
            if selected
            else {}
        )
        records = []
        for item in selected:
            current = available.get(item["source_id"])
            if (
                current
                and current["session_id"] == item["session_id"]
                and current["request_id"] == item["request_id"]
            ):
                records.append(
                    {
                        k: current[k]
                        for k in (
                            "source_id",
                            "session_id",
                            "source_kind",
                            "masked_text",
                            "recorded_at",
                        )
                    }
                )
        return {"session_id": session_id, "sources": records}

    def amend_memory(self, scope, session_id, request):
        key = fingerprint(request)
        with self.transaction(write=True) as db:
            session = self.session_row(db, scope, session_id)
            if session["status"] != "closed":
                raise PrivacyError("memory_source_must_be_closed")
            prior = db.execute(
                "SELECT input_hash,response FROM memory_amendment_operations WHERE scope=? AND session_id=? AND request_id=?",
                (scope, session_id, request["request_id"]),
            ).fetchone()
            if prior:
                if prior["input_hash"] != key:
                    raise PrivacyError("request_id_conflict")
                return json.loads(prior["response"])
            source = db.execute(
                "SELECT user_payload,created_at FROM conversation_turns WHERE scope=? AND session_id=? AND request_id=?",
                (scope, session_id, request["source_request_id"]),
            ).fetchone()
            if source is None:
                raise PrivacyError("memory_source_not_found")
            old = db.execute(
                "SELECT revision,payload,deleted FROM memory_amendments WHERE scope=? AND session_id=? AND source_request_id=?",
                (scope, session_id, request["source_request_id"]),
            ).fetchone()
            revision = old["revision"] if old else 0
            if revision != request["expected_memory_revision"]:
                raise PrivacyError("stale_memory_revision")
            if not old or not old["deleted"]:
                old_source = fingerprint(
                    [
                        scope,
                        session["registry_id"],
                        session_id,
                        request["source_request_id"],
                    ]
                    + ([revision] if revision else [])
                )
                old_payload = json.loads(
                    old["payload"] if old else source["user_payload"]
                )
                chunk_id = fingerprint([old_source, old_payload["masked_text"]])
                db.execute(
                    "INSERT OR IGNORE INTO memory_cleanup VALUES (?,?,?,?)",
                    (scope, session_id, request["request_id"], chunk_id),
                )
                db.execute(
                    "INSERT OR IGNORE INTO memory_cleanup VALUES (?,?,?,?)",
                    (
                        scope,
                        session_id,
                        request["request_id"],
                        fingerprint(
                            [old_source, recallable_text(old_payload["masked_text"])]
                        ),
                    ),
                )
            # A diary may contain this utterance after editing. Purge its cached
            # vectors too; source-version checks revoke retrieval atomically below.
            for entry in db.execute(
                "SELECT * FROM diary_entries WHERE scope=? AND session_id=?",
                (scope, session_id),
            ):
                if not any(
                    src["request_id"] == request["source_request_id"]
                    for src in json.loads(entry["sources"])
                ):
                    continue
                diary_source = diary_source_id(scope, session["registry_id"], entry)
                db.executemany(
                    "INSERT OR IGNORE INTO memory_cleanup VALUES (?,?,?,?)",
                    [
                        (
                            scope,
                            session_id,
                            request["request_id"],
                            fingerprint([key, excerpt]),
                        )
                        for key, excerpt in diary_units(
                            diary_source, entry["masked_text"]
                        )
                    ],
                )
                db.execute(
                    "INSERT OR IGNORE INTO memory_cleanup VALUES (?,?,?,?)",
                    (
                        scope,
                        session_id,
                        request["request_id"],
                        fingerprint([diary_source, entry["masked_text"]]),
                    ),
                )
            deleted = request.get("delete", False)
            db.execute(
                "DELETE FROM conversation_memory_preferences WHERE scope=? AND registry_id=? AND session_id=? AND request_id=?",
                (
                    scope,
                    session["registry_id"],
                    session_id,
                    request["source_request_id"],
                ),
            )
            if not deleted and not session["memory_excluded"]:
                registry.put_preferences(
                    db,
                    scope,
                    session["registry_id"],
                    session_id,
                    request["source_request_id"],
                    source["created_at"],
                    request["message"]["masked_text"],
                )
            registry.advance(db, scope, session["registry_id"])
            db.execute(
                "INSERT OR REPLACE INTO memory_amendments VALUES (?,?,?,?,?,?)",
                (
                    scope,
                    session_id,
                    request["source_request_id"],
                    revision + 1,
                    canonical_json(request["message"]) if not deleted else None,
                    int(deleted),
                ),
            )
            db.execute(
                """INSERT INTO memory_epochs VALUES (?,?,1)
                ON CONFLICT(scope,registry_id) DO UPDATE SET epoch=epoch+1""",
                (scope, session["registry_id"]),
            )
            response = {
                "session_id": session_id,
                "source_request_id": request["source_request_id"],
                "memory_revision": revision + 1,
                "memory_deleted": deleted,
            }
            db.execute(
                "INSERT INTO memory_amendment_operations VALUES (?,?,?,?,?)",
                (
                    scope,
                    session_id,
                    request["request_id"],
                    key,
                    canonical_json(response),
                ),
            )
            return response

    def pending_memory_cleanup(self, scope, session_id, request_id):
        with self.transaction() as db:
            return {
                r[0]
                for r in db.execute(
                    "SELECT chunk_id FROM memory_cleanup WHERE scope=? AND session_id=? AND request_id=?",
                    (scope, session_id, request_id),
                )
            }

    def finish_memory_cleanup(self, scope, session_id, request_id):
        with self.transaction(write=True) as db:
            db.execute(
                "DELETE FROM memory_cleanup WHERE scope=? AND session_id=? AND request_id=?",
                (scope, session_id, request_id),
            )

    def exclude_memory(self, scope, session_id):
        with self.transaction(write=True) as db:
            session = self.session_row(db, scope, session_id)
            if session["status"] != "closed":
                raise PrivacyError("memory_source_must_be_closed")
            self.exclude_memory_in_transaction(db, scope, session)
            return {"session_id": session_id, "memory_excluded": True}

    @staticmethod
    def invalidate_memory(db, scope, registry_id):
        if not registry_id:
            return
        registry.advance(db, scope, registry_id)
        db.execute(
            """INSERT INTO memory_epochs VALUES (?,?,1)
            ON CONFLICT(scope,registry_id) DO UPDATE SET epoch=epoch+1""",
            (scope, registry_id),
        )

    @classmethod
    def exclude_memory_in_transaction(cls, db, scope, session):
        if session["memory_excluded"]:
            return
        db.execute(
            "DELETE FROM conversation_memory_preferences WHERE scope=? AND registry_id=? AND session_id=?",
            (scope, session["registry_id"], session["session_id"]),
        )
        db.execute(
            "UPDATE conversations SET memory_excluded=1 WHERE scope=? AND session_id=?",
            (scope, session["session_id"]),
        )
        cls.invalidate_memory(db, scope, session["registry_id"])

    def snapshot(self, scope, session_id):
        # 세션의 버전과 턴을 같은 읽기 트랜잭션에서 조회한다.
        with self.transaction() as db:
            session = self.session_row(db, scope, session_id)
            rows = db.execute(
                "SELECT * FROM conversation_turns WHERE scope=? AND session_id=? ORDER BY turn_index",
                (scope, session_id),
            ).fetchall()
            turns = [
                {
                    "request_id": row["request_id"],
                    "input_hash": row["input_hash"],
                    "turn_index": row["turn_index"],
                    "payload": json.loads(row["user_payload"]),
                    "reply": row["assistant_text"],
                    "action": row["assistant_action"],
                    "response": json.loads(row["response"]),
                    "model_id": row["model_id"],
                    "prompt_version": row["prompt_version"],
                    "created_at": row["created_at"],
                }
                for row in rows
            ]
            return session, turns

    def pending_generation(self, scope, session_id):
        with self.transaction() as db:
            row = db.execute(
                "SELECT * FROM conversation_generations WHERE scope=? AND session_id=?",
                (scope, session_id),
            ).fetchone()
            if row is None:
                return None
            return {
                "request_id": row["request_id"],
                "attempt": row["attempt"],
                "status": "unresolved",
                "message": json.loads(row["request_body"])["message"],
                "duplicate_cost_possible": True,
            }

    def begin_generation(self, scope, session_id, request, key, consent):
        request_id = request["message"]["request_id"]
        with self.transaction(write=True) as db:
            session = self.session_row(db, scope, session_id)
            if session["status"] != "active":
                raise PrivacyError("conversation_closed")
            if session["revision"] != request["expected_revision"]:
                raise PrivacyError("stale_conversation_revision")
            row = db.execute(
                "SELECT * FROM conversation_generations WHERE scope=? AND session_id=?",
                (scope, session_id),
            ).fetchone()
            attempt = 1
            if row:
                if row["request_id"] != request_id:
                    raise PrivacyError("bedrock_outcome_unknown")
                if row["input_hash"] != key:
                    raise PrivacyError("request_id_conflict")
                if consent is None:
                    raise PrivacyError("bedrock_outcome_unknown")
                if consent != row["attempt"]:
                    raise PrivacyError("stale_regeneration_attempt")
                attempt = row["attempt"] + 1
            elif consent is not None:
                raise PrivacyError("stale_regeneration_attempt")
            db.execute(
                "INSERT OR REPLACE INTO conversation_generations VALUES (?,?,?,?,?,?,?)",
                (
                    scope,
                    session_id,
                    request_id,
                    key,
                    canonical_json(request),
                    attempt,
                    timestamp(),
                ),
            )
            # Take the style in the same transaction that reserves the model call.
            return session["style"]

    def clear_generation(self, scope, session_id, request_id):
        with self.transaction(write=True) as db:
            self.delete_generation(db, scope, session_id, request_id)

    @staticmethod
    def delete_generation(db, scope, session_id, request_id):
        db.execute(
            "DELETE FROM conversation_generations WHERE scope=? AND session_id=? AND request_id=?",
            (scope, session_id, request_id),
        )

    def view(self, scope, session_id):
        session, turns = self.snapshot(scope, session_id)
        return {
            "session_id": session_id,
            "status": session["status"],
            "revision": session["revision"],
            "style": session["style"],
            "created_at": session["created_at"],
            "updated_at": session["updated_at"],
            "pending_generation": self.pending_generation(scope, session_id),
            "turns": [
                {
                    "request_id": turn["request_id"],
                    "turn_index": turn["turn_index"],
                    "user": turn["payload"],
                    "assistant": {
                        "masked_reply": turn["reply"],
                        "action": turn["action"],
                    },
                    "model_id": turn["model_id"],
                    "prompt_version": turn["prompt_version"],
                    "created_at": turn["created_at"],
                }
                for turn in turns
            ],
        }

    def commit_turn(
        self, scope, session_id, request, key, response, model_id, prompt_version
    ):
        request_id = request["message"]["request_id"]
        with self.transaction(write=True) as db:
            session = self.session_row(db, scope, session_id)
            self.require_memory_epoch(db, scope, session)
            prior = db.execute(
                "SELECT input_hash,response FROM conversation_turns WHERE scope=? AND session_id=? AND request_id=?",
                (scope, session_id, request_id),
            ).fetchone()
            if prior:
                if prior["input_hash"] != key:
                    raise PrivacyError("request_id_conflict")
                return json.loads(prior["response"])
            if session["status"] != "active":
                raise PrivacyError("conversation_closed")
            if session["revision"] != request["expected_revision"]:
                raise PrivacyError("stale_conversation_revision")
            now = timestamp()
            changed = db.execute(
                "UPDATE conversations SET revision=revision+1,updated_at=? WHERE scope=? AND session_id=? AND status='active' AND revision=?",
                (now, scope, session_id, request["expected_revision"]),
            ).rowcount
            if changed != 1:
                raise PrivacyError("stale_conversation_revision")
            db.execute(
                "INSERT INTO conversation_turns VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    scope,
                    session_id,
                    request_id,
                    key,
                    response["revision"],
                    canonical_json(request["message"]),
                    response["masked_reply"],
                    response["action"],
                    canonical_json(response),
                    model_id,
                    prompt_version,
                    now,
                ),
            )
            self.delete_generation(db, scope, session_id, request_id)
            if registry.put_preferences(
                db,
                scope,
                session["registry_id"],
                session_id,
                request_id,
                now,
                request["message"]["masked_text"],
            ):
                db.execute(
                    """INSERT INTO memory_epochs VALUES (?,?,1)
                    ON CONFLICT(scope,registry_id) DO UPDATE SET epoch=epoch+1""",
                    (scope, session["registry_id"]),
                )
                db.execute(
                    "UPDATE conversations SET memory_epoch=? WHERE scope=? AND session_id=?",
                    (self.epoch(db, scope, session["registry_id"]), scope, session_id),
                )
            return response

    def close(self, scope, session_id, request, key):
        with self.transaction(write=True) as db:
            session = self.session_row(db, scope, session_id)
            if session["close_request_id"] == request["request_id"]:
                if session["close_input_hash"] != key:
                    raise PrivacyError("request_id_conflict")
                return json.loads(session["close_response"])
            if session["status"] == "closed":
                raise PrivacyError("conversation_closed")
            if session["revision"] != request["expected_revision"]:
                raise PrivacyError("stale_conversation_revision")
            response = {
                "session_id": session_id,
                "request_id": request["request_id"],
                "status": "closed",
                "revision": session["revision"],
            }
            now = timestamp()
            db.execute(
                "UPDATE conversations SET status='closed',close_request_id=?,close_input_hash=?,close_response=?,closed_at=?,updated_at=? WHERE scope=? AND session_id=?",
                (
                    request["request_id"],
                    key,
                    canonical_json(response),
                    now,
                    now,
                    scope,
                    session_id,
                ),
            )
            registry.advance(db, scope, session["registry_id"])
            return response
