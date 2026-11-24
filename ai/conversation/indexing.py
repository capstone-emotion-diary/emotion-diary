"""Derived vectors are prepared after a save, never inside the source transaction."""

import sqlite3

from privacy_memory.memory import unit_vector
from privmask.protocol import PrivacyError


def ensure_tables(store):
    with store.transaction(write=True) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS memory_preindex_sources(
            scope TEXT NOT NULL,registry_id TEXT NOT NULL,session_id TEXT NOT NULL,
            chunk_id TEXT NOT NULL,PRIMARY KEY(scope,registry_id,session_id,chunk_id))""")
        db.execute("""CREATE TABLE IF NOT EXISTS memory_preindex_state(
            scope TEXT NOT NULL,session_id TEXT NOT NULL,status TEXT NOT NULL,
            error_code TEXT NOT NULL,PRIMARY KEY(scope,session_id))""")


def preindex_saved_session(store, memory, scope, session_id):
    """A recoverable index failure must not discard an already saved diary.

    Retry by replaying the save/close operation or calling this function again.
    Retrieval still lazily repairs missing vectors. This prototype has no worker.
    """
    if memory is None:
        return False
    session, _ = store.snapshot(scope, session_id)
    if not session["registry_id"]:
        return False
    ensure_tables(store)
    with store.transaction(write=True) as db:
        db.execute(
            "INSERT OR REPLACE INTO memory_preindex_state VALUES (?,?,'pending','')",
            (scope, session_id),
        )
    try:
        memory.index_session(scope, session["registry_id"], session_id)
    except Exception as exc:
        if not isinstance(
            exc, (ImportError, OSError, PrivacyError, sqlite3.Error)
        ) and not type(exc).__module__.startswith(("psycopg", "onnxruntime.")):
            raise
        # Store a bounded category, never raw exception messages or source text.
        with store.transaction(write=True) as db:
            db.execute(
                "UPDATE memory_preindex_state SET error_code=? WHERE scope=? AND session_id=?",
                ("index_unavailable", scope, session_id),
            )
        return False
    with store.transaction(write=True) as db:
        db.execute(
            "UPDATE memory_preindex_state SET status='ready',error_code='' WHERE scope=? AND session_id=?",
            (scope, session_id),
        )
    return True


def sync_vectors(memory, scope, registry_id, session_id):
    store = memory.store
    ensure_tables(store)
    session, _ = store.snapshot(scope, session_id)
    if session["registry_id"] != registry_id:
        raise PrivacyError("conversation_not_found")
    # This exception to closed-only source enumeration is only for pre-indexing.
    # Normal retrieve() does not request it, so active sessions stay invisible.
    sources = [
        s
        for s in store.memory_sources(
            scope, registry_id, indexing_session_id=session_id
        )
        if s["session_id"] == session_id
    ]
    chunks = memory.chunks(sources)
    with store.transaction() as db:
        old_ids = {
            r[0]
            for r in db.execute(
                "SELECT chunk_id FROM memory_preindex_sources WHERE scope=? AND registry_id=? AND session_id=?",
                (scope, registry_id, session_id),
            )
        }
    existing = memory.index.get(memory.embedder.identity, set(chunks))
    missing = {
        i: unit_vector(memory.embedder.embed(c["masked_text"]))
        for i, c in chunks.items()
        if i not in existing
    }
    memory.index.put(memory.embedder.identity, missing)
    obsolete = old_ids - set(chunks)
    if obsolete:
        memory.index.delete(obsolete)
    with store.transaction(write=True) as db:
        db.execute(
            "DELETE FROM memory_preindex_sources WHERE scope=? AND registry_id=? AND session_id=?",
            (scope, registry_id, session_id),
        )
        db.executemany(
            "INSERT INTO memory_preindex_sources VALUES (?,?,?,?)",
            [(scope, registry_id, session_id, i) for i in chunks],
        )
    return len(missing)


def saved_chunk_ids(store, scope, registry_id, session_id):
    """Include prior segmentation formats when physically clearing stored vectors."""
    ensure_tables(store)
    with store.transaction() as db:
        return {
            r[0]
            for r in db.execute(
                "SELECT chunk_id FROM memory_preindex_sources WHERE scope=? AND registry_id=? AND session_id=?",
                (scope, registry_id, session_id),
            )
        }
