"""Migration publication and derived-cache repair contracts."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from unittest.mock import patch

import pytest

from conversation.binary_cache import BinarySQLiteVectorIndex, migrate_json_cache
from conversation.config import ConversationSettings
from conversation.memory import SQLiteVectorIndex, configured_vector_index
from privmask.protocol import PrivacyError


def fixture(tmp_path):
    source = tmp_path / "json.sqlite3"
    index = SQLiteVectorIndex(source)
    index.put("v1", {"a": [0.0, -0.0, 0.12345678901234567], "b": [1e-300, -1e200, 1.0]})
    return source, tmp_path / "binary.sqlite3"


def test_migration_roundtrip_source_unchanged_and_restart(tmp_path):
    source, target = fixture(tmp_path)
    before = source.read_bytes()
    result = migrate_json_cache(source, target, offline=True)
    assert result["rows"] == 2
    assert source.read_bytes() == before
    assert BinarySQLiteVectorIndex(target).get("v1", {"a", "b"}) == SQLiteVectorIndex(
        source
    ).get("v1", {"a", "b"})


def test_offline_confirmation_and_source_path_required(tmp_path):
    source, target = fixture(tmp_path)
    with pytest.raises(ValueError):
        migrate_json_cache(source, target)
    with pytest.raises(ValueError):
        migrate_json_cache(source, source, offline=True)
    with pytest.raises(FileNotFoundError):
        migrate_json_cache(tmp_path / "absent", target, offline=True)


def test_partial_target_rebuilt_only_when_explicit(tmp_path):
    source, target = fixture(tmp_path)
    with BinarySQLiteVectorIndex(target).connect() as db:
        db.execute("UPDATE memory_cache_format SET status='building'")
    before = target.read_bytes()
    with pytest.raises(FileExistsError):
        migrate_json_cache(source, target, offline=True)
    assert target.read_bytes() == before
    assert (
        migrate_json_cache(source, target, offline=True, replace_incomplete=True)[
            "rows"
        ]
        == 2
    )
    assert len(BinarySQLiteVectorIndex(target).get("v1", {"a", "b"})) == 2


@pytest.mark.parametrize("has_cache_tables", [False, True])
def test_replace_incomplete_preserves_unrelated_database(tmp_path, has_cache_tables):
    source, target = fixture(tmp_path)
    if has_cache_tables:
        with BinarySQLiteVectorIndex(target).connect() as db:
            db.execute("UPDATE memory_cache_format SET status='building'")
    with closing(sqlite3.connect(target)) as db:
        db.execute("CREATE TABLE diary_entries(body TEXT)")
        db.execute("INSERT INTO diary_entries VALUES ('saved diary')")
        db.commit()
    before = target.read_bytes()
    with pytest.raises(FileExistsError):
        migrate_json_cache(source, target, offline=True, replace_incomplete=True)
    assert target.read_bytes() == before


def test_ready_target_not_overwritten_even_with_flag(tmp_path):
    source, target = fixture(tmp_path)
    migrate_json_cache(source, target, offline=True)
    BinarySQLiteVectorIndex(target).put("new", {"live": [2.0]})
    before = target.read_bytes()
    with pytest.raises(FileExistsError):
        migrate_json_cache(source, target, offline=True, replace_incomplete=True)
    assert target.read_bytes() == before


def test_failed_validation_preserves_previous_target(tmp_path):
    source, target = fixture(tmp_path)
    with BinarySQLiteVectorIndex(target).connect() as db:
        db.execute("UPDATE memory_cache_format SET status='building'")
    before = target.read_bytes()
    with patch(
        "conversation.binary_cache.os.replace", side_effect=OSError("interrupted")
    ):
        with pytest.raises(OSError):
            migrate_json_cache(source, target, offline=True, replace_incomplete=True)
    assert target.read_bytes() == before
    assert not list(tmp_path.glob("*.migrating-*"))
    assert (
        migrate_json_cache(source, target, offline=True, replace_incomplete=True)[
            "rows"
        ]
        == 2
    )


def test_invalid_source_not_published(tmp_path):
    source, target = fixture(tmp_path)
    with closing(sqlite3.connect(source)) as db:
        db.execute("UPDATE memory_vectors SET embedding='[NaN]' WHERE chunk_id='a'")
        db.commit()
    with pytest.raises(PrivacyError):
        migrate_json_cache(source, target, offline=True)
    assert not target.exists()


@pytest.mark.parametrize(
    "damage", ["truncate", "checksum", "text", "dimension", "swap"]
)
def test_corrupt_blob_is_cache_miss_and_can_be_repaired(tmp_path, damage):
    index = BinarySQLiteVectorIndex(tmp_path / "cache")
    index.put("v1", {"a": [1.0, 0.0], "b": [0.0, 1.0]})
    with index.connect() as db:
        blob = db.execute(
            "SELECT embedding FROM memory_vectors WHERE chunk_id='a'"
        ).fetchone()[0]
        if damage == "truncate":
            blob = blob[:-1]
        if damage == "checksum":
            blob = blob[:-1] + bytes([blob[-1] ^ 1])
        if damage == "text":
            blob = "[1,0]"
        if damage == "dimension":
            blob = blob[:36] + b"\x03\x00\x00\x00" + blob[40:]
        if damage == "swap":
            blob = db.execute(
                "SELECT embedding FROM memory_vectors WHERE chunk_id='b'"
            ).fetchone()[0]
        db.execute("UPDATE memory_vectors SET embedding=? WHERE chunk_id='a'", (blob,))
    assert index.get("v1", {"a", "b"}) == {"b": [0.0, 1.0]}
    index.put("v1", {"a": [1.0, 0.0]})
    assert index.get("v1", {"a"}) == {"a": [1.0, 0.0]}


def test_batch_models_dimension_and_atomic_put(tmp_path):
    index = BinarySQLiteVectorIndex(tmp_path / "cache")
    values = {str(i): [1.0, 0.0] for i in range(1805)}
    index.put("v1", values)
    assert index.get("v1", set(values)) == values
    assert index.get("v1", set()) == {}
    index.put("v2", {"a": [1.0, 0.0, 0.0]})
    with pytest.raises(PrivacyError):
        index.put("v1", {"bad": [1.0]})
    assert not index.get("v1", {"bad"})
    assert index.get("v2", {"a"}) == {"a": [1.0, 0.0, 0.0]}


def test_wrong_format_rejected_default_binary_and_json_fallback(tmp_path):
    source, target = fixture(tmp_path)
    with pytest.raises(PrivacyError):
        BinarySQLiteVectorIndex(source)
    settings = ConversationSettings(database=str(tmp_path / "sessions"))
    assert type(configured_vector_index(settings)) is BinarySQLiteVectorIndex
    assert configured_vector_index(settings).path.endswith(".vectors.binary.sqlite3")
    legacy = ConversationSettings(
        database=settings.database, memory_sqlite_binary=False
    )
    assert type(configured_vector_index(legacy)) is SQLiteVectorIndex
    assert configured_vector_index(legacy).path.endswith(".vectors.sqlite3")


def test_concurrent_first_open(tmp_path):
    path = tmp_path / "new-cache"
    start = Barrier(16)

    def open_and_write(i):
        start.wait(timeout=10)
        BinarySQLiteVectorIndex(path).put("v1", {str(i): [1.0]})

    with ThreadPoolExecutor(max_workers=start.parties) as pool:
        list(pool.map(open_and_write, range(start.parties)))
    expected = {str(i): [1.0] for i in range(start.parties)}
    assert BinarySQLiteVectorIndex(path).get("v1", expected) == expected


def test_concurrent_repair_and_writes(tmp_path):
    index = BinarySQLiteVectorIndex(tmp_path / "cache")
    index.put("v1", {"bad": [1.0, 0.0]})
    with index.connect() as db:
        db.execute("UPDATE memory_vectors SET embedding=x'00'")

    def job(i):
        index.get("v1", {"bad"})
        index.put("v1", {str(i): [1.0, 0.0]})

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(job, range(32)))
    assert len(index.get("v1", {str(i) for i in range(32)})) == 32
    with index.connect() as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_real_retrieval_reembeds_corrupt_row(tmp_path):
    import test_conversation_preindex as fixtures

    case = fixtures.PreindexTest(methodName="test_restart_reuses_persisted_vectors")
    with patch.object(fixtures, "SQLiteVectorIndex", BinarySQLiteVectorIndex):
        case.setUp()
    try:
        sid, _ = case.session()
        case.close(sid)
        before = len(case.encoder.documents)
        with case.index.connect() as db:
            db.execute("UPDATE memory_vectors SET embedding=x'00'")
        records, status = case.memory.retrieve(
            "user", "registry", "식사한 일을 기억해?", [], set()
        )
        assert status == "provided" and records
        assert len(case.encoder.documents) == before + 1
        ids = set(case.memory.chunks(case.store.memory_sources("user", "registry")))
        assert len(case.index.get(case.encoder.identity, ids)) == 1
    finally:
        case.doCleanups()


def test_environment_opt_in_and_postgres_unchanged(monkeypatch, tmp_path):
    monkeypatch.setenv("CONVERSATION_MEMORY_SQLITE_BINARY", "true")
    assert ConversationSettings.from_environment().memory_sqlite_binary is True
    settings = ConversationSettings(
        memory_postgres_dsn="fixture-only", memory_sqlite_binary=True
    )
    with patch("conversation.memory.PostgresVectorIndex") as postgres:
        assert configured_vector_index(settings) is postgres.return_value
        postgres.assert_called_once_with("fixture-only")


def test_environment_default_binary_explicit_json_and_invalid_value(monkeypatch):
    monkeypatch.delenv("CONVERSATION_MEMORY_SQLITE_BINARY", raising=False)
    assert ConversationSettings.from_environment().memory_sqlite_binary is True
    monkeypatch.setenv("CONVERSATION_MEMORY_SQLITE_BINARY", "false")
    assert ConversationSettings.from_environment().memory_sqlite_binary is False
    monkeypatch.setenv("CONVERSATION_MEMORY_SQLITE_BINARY", "invalid")
    assert ConversationSettings.from_environment().configuration_error is True


@pytest.mark.parametrize("binary", [False, True])
def test_configured_exclusion_cleanup_retry(tmp_path, binary):
    from dataclasses import replace

    import test_conversation_preindex as fixtures

    from conversation.memory import ConversationMemory, LazyConversationMemory

    case = fixtures.PreindexTest(methodName="test_restart_reuses_persisted_vectors")
    case.setUp()
    try:
        settings = replace(
            case.settings, database=case.store.path, memory_sqlite_binary=binary
        )
        index = configured_vector_index(settings)
        case.memory = ConversationMemory(case.store, case.encoder, index)
        case.chat.memory = case.memory
        sid, _ = case.session()
        case.close(sid)
        ids = set(case.memory.chunks(case.store.memory_sources("user", "registry")))
        assert index.get(case.encoder.identity, ids)
        lazy = LazyConversationMemory(case.store, settings)
        with patch.object(type(index), "delete", side_effect=OSError("fixture outage")):
            assert lazy.exclude("user", sid)["index_cleanup_pending"]
        assert not case.store.memory_sources("user", "registry")
        assert index.get(case.encoder.identity, ids)
        assert "index_cleanup_pending" not in lazy.exclude("user", sid)
        assert not index.get(case.encoder.identity, ids)
    finally:
        case.doCleanups()
