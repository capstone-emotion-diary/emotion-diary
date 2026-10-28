"""사용자·세션 범위의 SQLite 저장과 짧은 트랜잭션."""

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from privmask.protocol import PrivacyError, canonical_json, fingerprint


def timestamp():
    return datetime.now(timezone.utc).isoformat()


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

            columns = {r[1] for r in db.execute("PRAGMA table_info(conversations)")}
            for name, definition in {
                "registry_id": "TEXT NOT NULL DEFAULT ''",
                "memory_epoch": "INTEGER NOT NULL DEFAULT 0",
                "memory_excluded": "INTEGER NOT NULL DEFAULT 0",
            }.items():
                if name not in columns:
                    db.execute(
                        f"ALTER TABLE conversations ADD COLUMN {name} {definition}"
                    )
            db.execute("""CREATE TABLE IF NOT EXISTS memory_epochs(
                scope TEXT NOT NULL,registry_id TEXT NOT NULL,epoch INTEGER NOT NULL,
                PRIMARY KEY(scope,registry_id))""")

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

    def create(self, scope, request_id, registry_id=""):
        with self.transaction(write=True) as db:
            existing = db.execute(
                "SELECT creation_response,registry_id FROM conversations WHERE scope=? AND creation_request_id=?",
                (scope, request_id),
            ).fetchone()
            if existing:
                if existing[1] != registry_id:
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
                "UPDATE conversations SET registry_id=?,memory_epoch=? WHERE scope=? AND session_id=?",
                (registry_id, self.epoch(db, scope, registry_id), scope, session_id),
            )
            return response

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

    def memory_sources(self, scope, registry_id, *, include_excluded=False):
        if not registry_id:
            return []
        with self.transaction() as db:
            rows = db.execute(
                """SELECT t.session_id,t.request_id,t.user_payload,t.created_at,t.turn_index
                FROM conversation_turns t JOIN conversations c
                ON t.scope=c.scope AND t.session_id=c.session_id
                WHERE c.scope=? AND c.registry_id=? AND c.status='closed'
                AND (?=1 OR c.memory_excluded=0) ORDER BY t.created_at,t.request_id""",
                (scope, registry_id, int(include_excluded)),
            ).fetchall()
        from .context import people

        result, contexts = [], {}
        for r in rows:
            text = json.loads(r["user_payload"])["masked_text"]
            explicit = people(text)
            if len(explicit) == 1:
                contexts[r["session_id"]] = explicit
            result.append(
                {
                    "source_id": fingerprint(
                        [scope, registry_id, r["session_id"], r["request_id"]]
                    ),
                    "session_id": r["session_id"],
                    "request_id": r["request_id"],
                    "recorded_at": r["created_at"],
                    "masked_text": text,
                    "turn_index": r["turn_index"],
                    "context_people": sorted(
                        explicit or contexts.get(r["session_id"], set())
                    ),
                }
            )
        return result

    def exclude_memory(self, scope, session_id):
        with self.transaction(write=True) as db:
            session = self.session_row(db, scope, session_id)
            if session["status"] != "closed":
                raise PrivacyError("memory_source_must_be_closed")
            if not session["memory_excluded"]:
                db.execute(
                    "UPDATE conversations SET memory_excluded=1 WHERE scope=? AND session_id=?",
                    (scope, session_id),
                )
                db.execute(
                    """INSERT INTO memory_epochs VALUES (?,?,1)
                    ON CONFLICT(scope,registry_id) DO UPDATE SET epoch=epoch+1""",
                    (scope, session["registry_id"]),
                )
            return {"session_id": session_id, "memory_excluded": True}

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
            return response
