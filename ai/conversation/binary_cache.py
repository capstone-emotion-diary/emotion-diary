"""Versioned SQLite float64 cache; corrupt rows are treated as cache misses.

Migration is explicitly offline and publishes only a fully verified new file.
The legacy JSON cache and source diaries are never modified.
"""

import hashlib
import json
import math
import os
import sqlite3
import struct
import tempfile
from contextlib import closing
from pathlib import Path

from privmask.protocol import PrivacyError

from .memory import SQLiteVectorIndex

FORMAT = "float64-le-sha256-v1"
MAGIC = b"EDV1"
MAX_DIMENSION = 65536


def encode(model, key, vector):
    values = list(vector)
    if not 0 < len(values) <= MAX_DIMENSION or any(
        isinstance(x, bool) or not isinstance(x, (float, int)) or not math.isfinite(x)
        for x in values
    ):
        raise PrivacyError("invalid_memory_vector")
    payload = struct.pack("<I", len(values)) + struct.pack(f"<{len(values)}d", *values)
    identity = json.dumps([model, key], ensure_ascii=False).encode("utf-8")
    return MAGIC + hashlib.sha256(identity + payload).digest() + payload


def decode(model, key, blob, dimension):
    if not isinstance(blob, bytes) or len(blob) < 40 or blob[:4] != MAGIC:
        raise ValueError("invalid cache format")
    count = struct.unpack("<I", blob[36:40])[0]
    if (
        not 0 < count <= MAX_DIMENSION
        or count != dimension
        or len(blob) != 40 + count * 8
    ):
        raise ValueError("invalid cache dimension")
    identity = json.dumps([model, key], ensure_ascii=False).encode("utf-8")
    if hashlib.sha256(identity + blob[36:]).digest() != blob[4:36]:
        raise ValueError("invalid cache checksum")
    values = list(struct.unpack(f"<{count}d", blob[40:]))
    if not all(math.isfinite(x) for x in values):
        raise ValueError("nonfinite cache vector")
    return values


class BinarySQLiteVectorIndex(SQLiteVectorIndex):
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            # Serialize the first schema check and all DDL across connections.
            db.execute("BEGIN IMMEDIATE")
            tables = {
                r[0]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if tables and "memory_cache_format" not in tables:
                raise PrivacyError("memory_cache_format_mismatch")
            if tables:
                marker = db.execute(
                    "SELECT format,status FROM memory_cache_format"
                ).fetchall()
                if marker != [(FORMAT, "ready")]:
                    raise PrivacyError("memory_cache_format_mismatch")
            else:
                db.execute(
                    "CREATE TABLE memory_cache_format(format TEXT NOT NULL,status TEXT NOT NULL)"
                )
                db.execute(
                    "INSERT INTO memory_cache_format VALUES (?,?)", (FORMAT, "ready")
                )
                db.execute(
                    "CREATE TABLE memory_vector_dimensions(model_id TEXT PRIMARY KEY,dimension INTEGER NOT NULL)"
                )
                db.execute(
                    "CREATE TABLE memory_vectors(model_id TEXT NOT NULL,chunk_id TEXT NOT NULL,embedding BLOB NOT NULL,PRIMARY KEY(model_id,chunk_id))"
                )
                db.execute(
                    "CREATE INDEX memory_vectors_chunk ON memory_vectors(chunk_id)"
                )

    def get(self, model_id, ids):
        result = {}
        with self.connect() as db:
            row = db.execute(
                "SELECT dimension FROM memory_vector_dimensions WHERE model_id=?",
                (model_id,),
            ).fetchone()
            dimension = row[0] if row else None
            ids = sorted(ids)
            for start in range(0, len(ids), 900):
                batch = ids[start : start + 900]
                marks = ",".join("?" for _ in batch)
                rows = db.execute(
                    f"SELECT chunk_id,embedding FROM memory_vectors WHERE model_id=? AND chunk_id IN ({marks})",
                    (model_id, *batch),
                ).fetchall()
                for key, blob in rows:
                    try:
                        result[key] = decode(model_id, key, blob, dimension)
                    except (ValueError, TypeError, struct.error):
                        # Compare the old bytes so a concurrent valid replacement survives.
                        db.execute(
                            "DELETE FROM memory_vectors WHERE model_id=? AND chunk_id=? AND embedding=?",
                            (model_id, key, blob),
                        )
        return result

    def put(self, model_id, values):
        if not values:
            return
        encoded = [
            (model_id, k, encode(model_id, k, v), len(v)) for k, v in values.items()
        ]
        dimensions = {r[3] for r in encoded}
        if len(dimensions) != 1:
            raise PrivacyError("memory_embedding_contract_changed")
        dimension = dimensions.pop()
        with self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO memory_vector_dimensions VALUES (?,?)",
                (model_id, dimension),
            )
            actual = db.execute(
                "SELECT dimension FROM memory_vector_dimensions WHERE model_id=?",
                (model_id,),
            ).fetchone()[0]
            if actual != dimension:
                raise PrivacyError("memory_embedding_contract_changed")
            db.executemany(
                "INSERT OR REPLACE INTO memory_vectors VALUES (?,?,?)",
                [r[:3] for r in encoded],
            )


def migrate_json_cache(source, destination, *, offline=False, replace_incomplete=False):
    """Stop application writers first. Never merges a stale JSON backup into a live cache."""
    if not offline:
        raise ValueError("Stop application writers and explicitly pass offline=True")
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination:
        raise ValueError("source and destination must differ")
    if not source.is_file():
        raise FileNotFoundError(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        with closing(
            sqlite3.connect(destination.as_uri() + "?mode=ro", uri=True)
        ) as db:
            tables = {
                r[0]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            building = tables == {
                "memory_cache_format",
                "memory_vector_dimensions",
                "memory_vectors",
            } and db.execute(
                "SELECT format,status FROM memory_cache_format"
            ).fetchall() == [(FORMAT, "building")]
        if not (replace_incomplete and building):
            raise FileExistsError(
                "Existing cache preserved; use a new path (or replace_incomplete for an unfinished migration)"
            )
    fd, temporary = tempfile.mkstemp(
        prefix=destination.name + ".migrating-", dir=destination.parent
    )
    os.close(fd)
    temp = Path(temporary)
    try:
        index = BinarySQLiteVectorIndex(temp)
        with index.connect() as db:
            db.execute("UPDATE memory_cache_format SET status='building'")
        with closing(
            sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
        ) as original:
            original.execute("BEGIN")
            cursor = original.execute(
                "SELECT model_id,chunk_id,embedding FROM memory_vectors ORDER BY model_id,chunk_id"
            )
            count = 0
            while rows := cursor.fetchmany(500):
                by_model = {}
                for model, key, value in rows:
                    by_model.setdefault(model, {})[key] = json.loads(value)
                for model, values in by_model.items():
                    index.put(model, values)
                count += len(rows)
            # Compare every row, including exact float64 bits, before publishing.
            with index.connect() as db:
                if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("cache integrity check failed")
                if (
                    db.execute("SELECT count(*) FROM memory_vectors").fetchone()[0]
                    != count
                ):
                    raise ValueError("cache row count mismatch")
                for model, key, value in original.execute(
                    "SELECT model_id,chunk_id,embedding FROM memory_vectors"
                ):
                    blob = db.execute(
                        "SELECT embedding FROM memory_vectors WHERE model_id=? AND chunk_id=?",
                        (model, key),
                    ).fetchone()[0]
                    if blob != encode(model, key, json.loads(value)):
                        raise ValueError("cache conversion mismatch")
                db.execute("UPDATE memory_cache_format SET status='ready'")
        with temp.open("r+b") as stream:
            os.fsync(stream.fileno())
        os.replace(temp, destination)
        return {
            "rows": count,
            "format": FORMAT,
            "source_preserved": True,
            "destination": str(destination),
        }
    finally:
        temp.unlink(missing_ok=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Offline, verified JSON → binary cache migration"
    )
    parser.add_argument("source")
    parser.add_argument("destination")
    parser.add_argument(
        "--offline",
        action="store_true",
        required=True,
        help="Confirm application writers are stopped",
    )
    parser.add_argument("--replace-incomplete", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            migrate_json_cache(
                args.source,
                args.destination,
                offline=args.offline,
                replace_incomplete=args.replace_incomplete,
            )
        )
    )
