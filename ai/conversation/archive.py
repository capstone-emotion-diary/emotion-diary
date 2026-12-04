"""Account-scoped saved diary projections and mutations."""

import json
import sqlite3

from privmask.protocol import PrivacyError, fingerprint, refs_for, valid_id

from .evidence import diary_units, recallable_text
from .protocol import fields, revision, turn_request
from .store import diary_source_current, diary_source_id, timestamp

LATEST_ENTRIES = """
    SELECT d.*, c.created_at AS started_at, c.registry_id,
           c.revision AS current_conversation_revision
    FROM diary_entries d
    JOIN conversations c USING(scope,session_id)
    WHERE d.scope=? AND NOT EXISTS (
        SELECT 1 FROM diary_entries newer
        WHERE newer.scope=d.scope AND newer.session_id=d.session_id
          AND (newer.created_at,newer.entry_id)>(d.created_at,d.entry_id)
    )
"""


MOOD_LABELS = {"기쁨", "평온", "설렘", "슬픔", "불안", "분노", "지침", "복합적"}


class DiaryArchive:
    def __init__(self, store, memory=None):
        self.store = store
        self.memory = memory

    def list(self, scope):
        valid_id(scope)
        with self.store.transaction() as db:
            entries = db.execute(
                LATEST_ENTRIES + " ORDER BY d.created_at DESC,d.entry_id DESC",
                (scope,),
            ).fetchall()
            amendments = self._amendments(db, scope)
            return {"entries": [self._project(row, amendments) for row in entries]}

    def view(self, scope, entry_id):
        valid_id(scope)
        valid_id(entry_id)
        with self.store.transaction() as db:
            return self._project(
                self._entry(db, scope, entry_id), self._amendments(db, scope)
            )

    def edit(self, scope, entry_id, body):
        if isinstance(body, dict) and "mood" in body:
            fields(body, {"request_id", "expected_revision", "mood"})
            mood = body["mood"]
            if mood is not None:
                fields(mood, {"score", "label"})
                if (
                    type(mood["score"]) is not int
                    or not 1 <= mood["score"] <= 5
                    or not isinstance(mood["label"], str)
                    or mood["label"] not in MOOD_LABELS
                ):
                    raise PrivacyError("invalid_diary_mood")
            return self._mutate(scope, entry_id, body, delete=False)
        expected = {"request_id", "expected_revision", "registry_id"}
        if isinstance(body, dict):
            expected |= {"title", "message"} & body.keys()
        fields(body, expected)
        if "title" not in body and "message" not in body:
            raise PrivacyError("diary_archive_edit_empty")
        valid_id(body["registry_id"])
        if body.get("title") is not None:
            self._validate_text(body["title"], 120)
        if "message" in body:
            self._validate_text(body["message"], 20000)
        return self._mutate(scope, entry_id, body, delete=False)

    def delete(self, scope, entry_id, body):
        fields(body, {"request_id", "expected_revision"})
        return self._mutate(scope, entry_id, body, delete=True)

    @staticmethod
    def _validate_text(payload, limit):
        turn_request({"expected_revision": 0, "message": payload}, limit)

    @staticmethod
    def _entry(db, scope, entry_id):
        row = db.execute(
            LATEST_ENTRIES + " AND d.entry_id=?", (scope, entry_id)
        ).fetchone()
        if row is None:
            raise PrivacyError("diary_entry_not_found")
        return row

    @staticmethod
    def _amendments(db, scope):
        return {
            (row["session_id"], row["source_request_id"]): row["revision"]
            for row in db.execute(
                "SELECT session_id,source_request_id,revision "
                "FROM memory_amendments WHERE scope=?",
                (scope,),
            )
        }

    @staticmethod
    def _project(row, amendments):
        text = row["masked_text"]
        title = row["masked_title"]
        return {
            "entry_id": row["entry_id"],
            "session_id": row["session_id"],
            "registry_id": row["registry_id"],
            "status": "confirmed" if diary_source_current(row, amendments) else "stale",
            "revision": row["archive_revision"],
            "mood": {"score": row["mood_score"], "label": row["mood_label"]}
            if row["mood_score"] is not None
            else None,
            "started_at": row["started_at"],
            "created_at": row["created_at"],
            "updated_at": row["archive_updated_at"] or row["created_at"],
            "masked_title": title,
            "masked_text": text,
            "allowed_entity_refs": refs_for(f"{title or ''}\n{text}"),
            "source_request_ids": [
                source["request_id"] for source in json.loads(row["sources"])
            ],
        }

    def _mutate(self, scope, entry_id, body, *, delete):
        valid_id(scope)
        valid_id(entry_id)
        request_id = body["request_id"]
        valid_id(request_id)
        revision(body["expected_revision"])
        key = fingerprint(["delete" if delete else "edit", body])
        cleanup_id = fingerprint(["diary_archive", entry_id, request_id])
        with self.store.transaction(write=True) as db:
            prior = db.execute(
                "SELECT input_hash,session_id,result_revision "
                "FROM diary_archive_operations WHERE scope=? AND entry_id=? AND request_id=?",
                (scope, entry_id, request_id),
            ).fetchone()
            if prior:
                if prior["input_hash"] != key:
                    raise PrivacyError("request_id_conflict")
                session_id = prior["session_id"]
                if delete:
                    response = {"entry_id": entry_id, "deleted": True}
                else:
                    entry = self._entry(db, scope, entry_id)
                    if entry["archive_revision"] != prior["result_revision"]:
                        raise PrivacyError("stale_diary_revision")
                    response = self._project(entry, self._amendments(db, scope))
            else:
                entry = self._entry(db, scope, entry_id)
                if entry["archive_revision"] != body["expected_revision"]:
                    raise PrivacyError("stale_diary_revision")
                session_id = entry["session_id"]
                if delete:
                    self._delete(db, scope, entry, cleanup_id)
                    response = {"entry_id": entry_id, "deleted": True}
                else:
                    entry = self._edit(db, scope, entry, body, cleanup_id)
                    response = self._project(entry, self._amendments(db, scope))
                db.execute(
                    "INSERT INTO diary_archive_operations VALUES (?,?,?,?,?,?)",
                    (
                        scope,
                        entry_id,
                        request_id,
                        key,
                        session_id,
                        None if delete else entry["archive_revision"],
                    ),
                )
        self._finish_cleanup(scope, session_id, cleanup_id)
        return response

    def _edit(self, db, scope, entry, body, cleanup_id):
        if "mood" in body:
            mood = body["mood"]
            score, label = (mood["score"], mood["label"]) if mood else (None, None)
            if (entry["mood_score"], entry["mood_label"]) != (score, label):
                db.execute(
                    "UPDATE diary_entries SET mood_score=?,mood_label=?,"
                    "archive_revision=archive_revision+1,archive_updated_at=? WHERE scope=? AND entry_id=?",
                    (score, label, timestamp(), scope, entry["entry_id"]),
                )
            return self._entry(db, scope, entry["entry_id"])
        if not entry["registry_id"] or body["registry_id"] != entry["registry_id"]:
            raise PrivacyError("diary_registry_mismatch")
        entry_id = entry["entry_id"]
        session_id = entry["session_id"]
        original_text = entry["masked_text"]
        original_title = entry["masked_title"]
        text = body["message"]["masked_text"] if "message" in body else original_text
        title = original_title
        if "title" in body:
            title = body["title"]["masked_text"] if body["title"] is not None else None
        if text == original_text and title == original_title:
            return entry

        db.execute(
            "UPDATE diary_entries SET masked_title=?,masked_text=?,"
            "archive_revision=archive_revision+1,archive_updated_at=? "
            "WHERE scope=? AND entry_id=?",
            (title, text, timestamp(), scope, entry_id),
        )
        if text != original_text:
            self._queue_cleanup(
                db, scope, session_id, cleanup_id, self._diary_vector_ids(scope, entry)
            )
            self.store.invalidate_memory(db, scope, entry["registry_id"])
            updated = db.execute(
                "UPDATE diary_drafts SET masked_text=?,revision=revision+1 "
                "WHERE scope=? AND session_id=? AND entry_id=? AND status='confirmed'",
                (text, scope, session_id, entry_id),
            )
            if updated.rowcount:
                self._expire_legacy_responses(db, scope, session_id)
        return self._entry(db, scope, entry_id)

    def _delete(self, db, scope, entry, cleanup_id):
        session_id = entry["session_id"]
        session = self.store.session_row(db, scope, session_id)
        chunk_ids = self._conversation_vector_ids(db, scope, session)
        for saved in db.execute(
            "SELECT * FROM diary_entries WHERE scope=? AND session_id=?",
            (scope, session_id),
        ):
            chunk_ids.update(
                self._diary_vector_ids(scope, saved, session["registry_id"])
            )
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='memory_preindex_sources' AND type='table'"
        ).fetchone():
            chunk_ids.update(
                row[0]
                for row in db.execute(
                    "SELECT chunk_id FROM memory_preindex_sources "
                    "WHERE scope=? AND registry_id=? AND session_id=?",
                    (scope, session["registry_id"], session_id),
                )
            )
            db.execute(
                "DELETE FROM memory_preindex_sources "
                "WHERE scope=? AND registry_id=? AND session_id=?",
                (scope, session["registry_id"], session_id),
            )
        self._queue_cleanup(db, scope, session_id, cleanup_id, chunk_ids)
        self.store.exclude_memory_in_transaction(db, scope, session)
        self._expire_legacy_responses(db, scope, session_id)
        db.execute(
            "DELETE FROM diary_entries WHERE scope=? AND session_id=?",
            (scope, session_id),
        )
        db.execute(
            "DELETE FROM diary_drafts WHERE scope=? AND session_id=?",
            (scope, session_id),
        )

    @staticmethod
    def _expire_legacy_responses(db, scope, session_id):
        # Keep the request key so a retry cannot rerun a superseded generation.
        db.execute(
            "UPDATE diary_operations SET response='null' WHERE scope=? AND session_id=?",
            (scope, session_id),
        )

    @staticmethod
    def _diary_vector_ids(scope, entry, registry_id=None):
        if registry_id is None:
            registry_id = entry["registry_id"]
        if not registry_id:
            return set()
        parent = diary_source_id(scope, registry_id, entry)
        text = entry["masked_text"]
        return {fingerprint([parent, text])} | {
            fingerprint([key, excerpt]) for key, excerpt in diary_units(parent, text)
        }

    @staticmethod
    def _conversation_vector_ids(db, scope, session):
        sid = session["session_id"]
        registry_id = session["registry_id"]
        if not registry_id:
            return set()
        ids = set()
        for row in db.execute(
            "SELECT t.request_id,t.user_payload,a.payload,a.revision "
            "FROM conversation_turns t LEFT JOIN memory_amendments a "
            "ON a.scope=t.scope AND a.session_id=t.session_id AND a.source_request_id=t.request_id "
            "WHERE t.scope=? AND t.session_id=?",
            (scope, sid),
        ):
            key = [scope, registry_id, sid, row["request_id"]]
            for payload, suffix in (
                (row["user_payload"], []),
                (row["payload"], [row["revision"]]),
            ):
                if payload is not None:
                    source_id = fingerprint(key + suffix)
                    text = json.loads(payload)["masked_text"]
                    ids.update(
                        fingerprint([source_id, part])
                        for part in (text, recallable_text(text))
                        if part
                    )
        return ids

    @staticmethod
    def _queue_cleanup(db, scope, session_id, cleanup_id, chunk_ids):
        db.executemany(
            "INSERT OR IGNORE INTO memory_cleanup VALUES (?,?,?,?)",
            ((scope, session_id, cleanup_id, key) for key in chunk_ids),
        )

    def _finish_cleanup(self, scope, session_id, cleanup_id):
        if self.memory is None:
            return
        pending = self.store.pending_memory_cleanup(scope, session_id, cleanup_id)
        if not pending:
            return
        try:
            self.memory.delete_ids(pending)
        except Exception as exc:
            if not isinstance(exc, (ImportError, OSError, sqlite3.Error)) and not type(
                exc
            ).__module__.startswith("psycopg"):
                raise
            # The catalog is already revoked. The same operation can retry deletion.
            return
        self.store.finish_memory_cleanup(scope, session_id, cleanup_id)
