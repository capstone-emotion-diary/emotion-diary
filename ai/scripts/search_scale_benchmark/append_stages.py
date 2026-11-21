"""Measure default-binary save preindexing and post-append retrieval, isolated fixtures."""

import argparse
import ctypes
import gc
import inspect
import json
import math
import os
import pathlib
import platform
import shutil
import statistics
import sys
import textwrap
import threading
import time
import types
import uuid
from collections import defaultdict
from unittest.mock import Mock, patch


class Counters(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [
        (n, ctypes.c_size_t)
        for n in (
            "peak",
            "rss",
            "qpp",
            "pp",
            "qpnp",
            "pnp",
            "page",
            "peakpage",
            "private",
        )
    ]


def ram():
    ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_ulong,
    ]
    p = Counters()
    p.cb = ctypes.sizeof(p)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(p), p.cb
    ):
        raise ctypes.WinError()
    return {"rss": p.rss, "private": p.private}


def stats(v):
    return {
        "count": len(v),
        "median_ms": statistics.median(v),
        "p95_ms": sorted(v)[math.ceil(len(v) * 0.95) - 1],
        "max_ms": max(v),
        "sum_ms": sum(v),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repo", type=pathlib.Path, required=True)
    p.add_argument("--model", type=pathlib.Path, required=True)
    p.add_argument("--fixture", type=pathlib.Path, required=True)
    p.add_argument("--out", type=pathlib.Path, required=True)
    p.add_argument("--new", type=int, default=100)
    p.add_argument("--repeat", type=int, default=8)
    a = p.parse_args()
    if os.name != "nt":
        p.error("This RAM probe uses Windows process counters")
    a.out.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(a.repo / "ai"))
    import conversation.diary as diary_module
    import conversation.memory as module
    import conversation.service as service_module
    from conversation.api import ConversationRuntime
    from conversation.binary_cache import migrate_json_cache
    from conversation.config import ConversationSettings
    from conversation.diary import DiaryService
    from privmask.protocol import POLICY_VERSION, SCHEMA_VERSION, TYPES, refs_for

    dbpath = a.out / "sessions.sqlite3"
    shutil.copyfile(a.fixture / "sources.sqlite3", dbpath)
    shutil.copyfile(a.fixture / "vectors.sqlite3", str(dbpath) + ".vectors.sqlite3")
    migration = migrate_json_cache(
        str(dbpath) + ".vectors.sqlite3",
        str(dbpath) + ".vectors.binary.sqlite3",
        offline=True,
    )
    os.environ.update(
        CONVERSATION_DB_PATH=str(dbpath),
        CONVERSATION_SERVER_SCOPE="bench",
        CONVERSATION_SERVER_TOKEN="synthetic-stage-measurement",
        CONVERSATION_MEMORY_ENABLED="true",
        CONVERSATION_MEMORY_E5_DIR=str(a.model),
    )
    os.environ.pop("CONVERSATION_MEMORY_SQLITE_BINARY", None)
    settings = ConversationSettings.from_environment()
    responder = Mock()
    responder.respond.return_value = {"reply": "알겠습니다.", "action": "respond"}
    with patch("conversation.api.ConversationResponder", return_value=responder):
        runtime = ConversationRuntime(settings)
        service = runtime.service()
    t = time.perf_counter()
    memory = service.memory.service()
    load_ms = (time.perf_counter() - t) * 1000
    assert type(memory.index).__name__ == "BinarySQLiteVectorIndex"
    result = {
        "model_initialization_ms": load_ms,
        "backend": type(memory.index).__name__,
        "model_identity": memory.embedder.identity,
        "python": sys.version,
        "platform": platform.platform(),
        "migration": migration,
        "new_records": a.new,
        "saves": [],
        "search_before": [],
        "search_after": [],
    }
    stage = ["idle"]
    phase = ["idle"]
    peak = defaultdict(lambda: {"rss": 0, "private": 0})
    stop = threading.Event()
    acc = defaultdict(float)
    calls = defaultdict(int)

    def sample():
        m = ram()
        for label in (stage[0] + "/total", stage[0] + "/" + phase[0]):
            for k in m:
                peak[label][k] = max(peak[label][k], m[k])
        return m

    def monitor():
        while not stop.wait(0.01):
            sample()

    worker = threading.Thread(target=monitor, daemon=True)
    worker.start()

    def instrument(obj, name, label):
        original = getattr(obj, name)

        def wrapped(*args, **kwargs):
            previous = phase[0]
            phase[0] = label
            sample()
            t = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                acc[label] += (time.perf_counter() - t) * 1000
                calls[label] += 1
                sample()
                phase[0] = previous

        setattr(obj, name, wrapped)

    instrument(diary_module, "preindex_saved_session", "preindex_total")
    instrument(service_module, "preindex_saved_session", "preindex_total")
    original_execute = DiaryService._execute

    def source_save(self, scope, sid, op, request):
        previous = phase[0]
        phase[0] = "confirm_source_commit" if op == "confirm_diary" else "draft_source"
        sample()
        t = time.perf_counter()
        try:
            return original_execute(self, scope, sid, op, request)
        finally:
            acc[phase[0]] += (time.perf_counter() - t) * 1000
            sample()
            phase[0] = previous

    DiaryService._execute = source_save
    for obj, name, label in [
        (memory.store, "memory_sources", "source_read"),
        (memory, "chunks", "chunk_ids"),
        (memory.index, "get", "cache_read_validate"),
        (memory.index, "put", "cache_write"),
        (memory.index, "delete", "cache_delete"),
        (memory.embedder, "embed", "document_embedding"),
        (memory.embedder, "embed_query", "query_embedding"),
    ]:
        instrument(obj, name, label)
    original_close = service.store.close

    def close(*args, **kwargs):
        previous = phase[0]
        phase[0] = "close_source_commit"
        t = time.perf_counter()
        try:
            return original_close(*args, **kwargs)
        finally:
            acc["close_source_commit"] += (time.perf_counter() - t) * 1000
            phase[0] = previous

    service.store.close = close
    # Sequential timers on a copy of production retrieve, no algorithm changes.
    code = textwrap.dedent(inspect.getsource(module.ConversationMemory.retrieve))
    probes = [
        (
            "        sources = self.store.memory_sources(scope, registry_id)",
            "source_read",
        ),
        (
            "        permitted_sources = [s for s in sources if memory_allowed(s, rules)]",
            "filter_and_chunk",
        ),
        ("        model_id = self.embedder.identity", "cache_read_validate"),
        ("        missing = {}", "missing_document_embeddings"),
        ("        self.index.put(model_id, missing)", "cache_write"),
        (
            "        query = unit_vector(self.embedder.embed_query(query_text))",
            "query_embedding",
        ),
        (
            "        dense = self.index.nearest(model_id, query, vectors, 20)",
            "dense_compare_sort",
        ),
        ("        query_terms = terms(query_text)", "lexical_fusion"),
        ("        selected, seen, size = [], set(), 0", "final_selection"),
    ]
    for anchor, label in probes:
        assert code.count(anchor) == 1, anchor
        code = code.replace(
            anchor, "        self._meter.mark(" + repr(label) + ")\n" + anchor
        )
    ns = {}
    exec(compile(code, "<measured-production-retrieve>", "exec"), module.__dict__, ns)
    memory.retrieve = types.MethodType(ns["retrieve"], memory)

    class Meter:
        def __init__(self):
            self.times = defaultdict(float)
            self.name = "request_policy"
            self.t = time.perf_counter()

        def mark(self, name):
            now = time.perf_counter()
            self.times[self.name] += (now - self.t) * 1000
            self.name = name
            self.t = time.perf_counter()
            phase[0] = name
            sample()

        def finish(self):
            self.mark("finished")
            return dict(self.times)

    def save():
        (a.out / "results.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def payload(text):
        return {
            "schema_version": SCHEMA_VERSION,
            "policy_version": POLICY_VERSION,
            "request_id": uuid.uuid4().hex,
            "masked_text": text,
            "entity_refs": refs_for(text),
            "active_types": list(TYPES),
        }

    def dispatch(op, sid=None, body=None):
        return runtime.dispatch(op, sid, body)

    def create():
        return dispatch(
            "create", body={"request_id": uuid.uuid4().hex, "registry_id": "reg"}
        )["session_id"]

    query = "지난 발표 연습을 기억해?"
    allowed = {f"[PERSON_{i:03d}]" for i in range(1, 5)}

    def searches(label):
        stage[0] = label
        for i in range(a.repeat):
            gc.collect()
            memory._meter = Meter()
            before = ram()
            prior = calls["document_embedding"]
            t = time.perf_counter()
            selected, status = service.memory.retrieve(
                "bench", "reg", query, [], allowed
            )
            total = (time.perf_counter() - t) * 1000
            phases = memory._meter.finish()
            after = sample()
            result[label].append(
                {
                    "iteration": i,
                    "total_ms": total,
                    "phases_ms": phases,
                    "new_document_embeddings": calls["document_embedding"] - prior,
                    "rss_before": before["rss"],
                    "rss_after": after["rss"],
                    "status": status,
                    "source_ids": [s["source_id"] for s in selected],
                }
            )
        save()

    try:
        gc.collect()
        result["loaded_ram"] = ram()
        searches("search_before")
        gc.collect()
        result["ram_before_addition"] = ram()
        baseline_docs = calls["document_embedding"]
        stage[0] = "save"
        batch_start = time.perf_counter()
        added = []
        for i in range(a.new):
            acc.clear()
            before = ram()
            phase[0] = "service_other"
            start = time.perf_counter()
            ops = {}
            t = time.perf_counter()
            sid = create()
            ops["create"] = (time.perf_counter() - t) * 1000
            msg = payload(f"신규 일기 {i}번 발표 연습을 마치고 점심에 국수를 먹었어.")
            for op, body in [
                ("turn", {"expected_revision": 0, "message": msg}),
                ("draft", {"request_id": uuid.uuid4().hex, "expected_revision": 1}),
            ]:
                t = time.perf_counter()
                response = dispatch(op, sid, body)
                ops[op] = (time.perf_counter() - t) * 1000
            draft = response
            t = time.perf_counter()
            dispatch(
                "confirm_diary",
                sid,
                {
                    "request_id": uuid.uuid4().hex,
                    "draft_id": draft["draft_id"],
                    "expected_draft_revision": draft["draft_revision"],
                    "confirmed": True,
                    "reviewed_source_ids": draft["source_request_ids"],
                },
            )
            ops["confirm"] = (time.perf_counter() - t) * 1000
            t = time.perf_counter()
            dispatch(
                "close", sid, {"request_id": uuid.uuid4().hex, "expected_revision": 1}
            )
            ops["close"] = (time.perf_counter() - t) * 1000
            result["saves"].append(
                {
                    "iteration": i,
                    "total_ms": (time.perf_counter() - start) * 1000,
                    "operations_ms": ops,
                    "nested_phases_ms": dict(acc),
                    "rss_before": before["rss"],
                    "rss_after": sample()["rss"],
                }
            )
            added.append(sid)
            if (i + 1) % 25 == 0:
                save()
                print("saved", i + 1, flush=True)
        result["save_batch_wall_ms"] = (time.perf_counter() - batch_start) * 1000
        result["new_document_embeddings_during_save"] = (
            calls["document_embedding"] - baseline_docs
        )
        gc.collect()
        result["ram_after_addition"] = ram()
        searches("search_after")
        gc.collect()
        result["ram_after_search"] = ram()
        stage[0] = "verification"
        sources = service.store.memory_sources("bench", "reg")
        chunks = memory.chunks(sources)
        values = memory.index.get(memory.embedder.identity, set(chunks))
        result["counts"] = {
            "global_sessions": None,
            "scope_sessions": None,
            "eligible_sources_after": len(sources),
            "current_vectors_after": len(values),
            "added_diaries_indexed": sum(s["session_id"] in added for s in sources),
        }
        with service.store.transaction() as db:
            result["counts"]["global_sessions"] = db.execute(
                "select count(*) from conversations"
            ).fetchone()[0]
            result["counts"]["scope_sessions"] = db.execute(
                "select count(*) from conversations where scope='bench'"
            ).fetchone()[0]
            result["pending_added"] = db.execute(
                "select count(*) from memory_preindex_state where status!='ready'"
            ).fetchone()[0]
            result["source_integrity"] = db.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
        with memory.index.connect() as db:
            result["cache_integrity"] = db.execute("PRAGMA integrity_check").fetchone()[
                0
            ]
        assert (
            result["new_document_embeddings_during_save"] == a.new
            and result["counts"]["added_diaries_indexed"] == a.new
        )
        assert all(
            x["new_document_embeddings"] == 0 and x["status"] == "provided"
            for label in ("search_before", "search_after")
            for x in result[label]
        )
        result["timings"] = {
            "save_total": stats([x["total_ms"] for x in result["saves"]]),
            "save_operations": {
                k: stats([x["operations_ms"][k] for x in result["saves"]])
                for k in result["saves"][0]["operations_ms"]
            },
            "save_nested_phases": {
                k: stats([x["nested_phases_ms"].get(k, 0) for x in result["saves"]])
                for k in sorted(
                    set().union(*(x["nested_phases_ms"] for x in result["saves"]))
                )
            },
        }
        for label in ("search_before", "search_after"):
            result["timings"][label] = {
                "total": stats([x["total_ms"] for x in result[label]]),
                "phases": {
                    k: stats([x["phases_ms"][k] for x in result[label]])
                    for k in result[label][0]["phases_ms"]
                },
            }
        result["sampled_peak_bytes"] = dict(peak)
        result["database_bytes"] = {
            f.name: f.stat().st_size for f in a.out.glob("*.sqlite3")
        }
        result["limitations"] = [
            "Short synthetic texts; existing 32 templates, new 100 unique numbered texts.",
            "Fixed responder; no external LLM, HTTP, UI or mobile.",
            "Save phase wrapper timings are nested and must not be summed.",
            "Windows process RSS/private sampled every 10ms; not a production memory guarantee.",
            "Model loading and offline migration excluded from save/search.",
            "8 identical query repeats; p95 is exploratory.",
        ]
        save()
        print("RESULT", a.out, flush=True)
    finally:
        stop.set()
        worker.join(timeout=2)


if __name__ == "__main__":
    main()
