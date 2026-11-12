"""Local-only, bounded #18 benchmark. Uses production retrieval with phase probes."""

import argparse
import ctypes
import gc
import inspect
import json
import math
import os
import platform
import sqlite3
import statistics
import sys
import textwrap
import threading
import time
from collections import defaultdict
from pathlib import Path


class ProcessMemory(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong)] + [
        (n, ctypes.c_size_t)
        for n in (
            "PeakWorkingSetSize",
            "WorkingSetSize",
            "QuotaPeakPagedPoolUsage",
            "QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage",
            "QuotaNonPagedPoolUsage",
            "PagefileUsage",
            "PeakPagefileUsage",
            "PrivateUsage",
        )
    ]


def ram():
    ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_ulong,
    ]
    p = ProcessMemory()
    p.cb = ctypes.sizeof(p)
    ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(p), p.cb
    )
    return {"rss": p.WorkingSetSize, "private": p.PrivateUsage}


class Meter:
    def __init__(self):
        self.times = defaultdict(float)
        self.phase = "request_policy"
        self.start = time.perf_counter()

    def mark(self, name):
        now = time.perf_counter()
        self.times[self.phase] += now - self.start
        self.start, self.phase = now, name

    def finish(self):
        self.mark("done")
        return {k: v * 1000 for k, v in self.times.items()}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--model", type=Path, required=True)
    p.add_argument("--folder", type=Path, required=True)
    p.add_argument("--size", type=int, default=1000)
    p.add_argument("--prepare", action="store_true")
    p.add_argument(
        "--state", choices=["warm", "cold", "partial", "selective"], default="warm"
    )
    p.add_argument("--repeat", type=int, default=8)
    p.add_argument("--scope-cap", type=int)
    p.add_argument("--cold-new", action="store_true")
    p.add_argument("--binary", action="store_true")
    p.add_argument("--rss-limit-mib", type=int, default=2200)
    args = p.parse_args()
    if args.binary and args.prepare:
        p.error(
            "Prepare the JSON fixture first, then rerun with --binary without --prepare"
        )
    args.folder.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.repo / "ai"))
    import conversation.memory as module
    from conversation.memory import ConversationMemory, SQLiteVectorIndex
    from conversation.store import ConversationStore
    from privacy_memory.semantic import E5Embedder
    from privmask.protocol import canonical_json, fingerprint

    result_path = (
        args.folder
        / f"{args.size}-{args.state}-{'prepare' if args.prepare else 'run'}-{os.getpid()}.json"
    )
    samples = []
    result = {
        "records_requested": args.size,
        "state": args.state,
        "scope_cap": args.scope_cap,
        "binary_float64": args.binary,
        "samples": samples,
        "platform": platform.platform(),
        "pid": os.getpid(),
        "model": str(args.model),
        "instrumentation": "Phase timers inserted into a copy of production retrieve(); no production mutation",
    }

    def checkpoint():
        result_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    stopping = threading.Event()
    peak = {"rss": 0, "private": 0}

    def monitor():
        while not stopping.wait(0.04):
            m = ram()
            for k in peak:
                peak[k] = max(peak[k], m[k])
            if m["rss"] > args.rss_limit_mib * 2**20:
                result.update(aborted="rss_guard", peak_bytes=peak)
                checkpoint()
                os._exit(75)

    threading.Thread(target=monitor, daemon=True).start()

    load = time.perf_counter()
    encoder = E5Embedder(args.model, windowed=True)
    result["load_ms"] = (time.perf_counter() - load) * 1000
    result["loaded_ram_bytes"] = ram()
    result["model_identity"] = encoder.identity
    doc_calls = [0]

    class Counting:
        identity = encoder.identity

        def embed(self, text):
            doc_calls[0] += 1
            if doc_calls[0] % 1000 == 0:
                print("document embeddings", doc_calls[0], flush=True)
            return encoder.embed(text)

        def embed_query(self, text):
            return encoder.embed_query(text)

    # Timed exact implementation; separate dot-product and full sort durations.
    from conversation.binary_cache import BinarySQLiteVectorIndex, migrate_json_cache

    BaseIndex = BinarySQLiteVectorIndex if args.binary else SQLiteVectorIndex

    class TimedIndex(BaseIndex):
        def nearest(self, model_id, query, vectors, limit):
            now = time.perf_counter()
            values = [
                (sum(a * b for a, b in zip(query, v, strict=True)), i)
                for i, v in vectors.items()
            ]
            self.dot_ms = (time.perf_counter() - now) * 1000
            now = time.perf_counter()
            ranked = sorted(values, reverse=True)[:limit]
            self.sort_ms = (time.perf_counter() - now) * 1000
            self.compared = len(vectors)
            return ranked

    folder = args.folder / str(args.size)
    folder.mkdir(exist_ok=True)
    source_path = folder / "sources.sqlite3"
    if args.scope_cap is not None:
        copy_path = folder / f"sources-scope-{args.scope_cap}.sqlite3"
        if not copy_path.exists():
            with (
                sqlite3.connect(source_path) as origin,
                sqlite3.connect(copy_path) as target,
            ):
                origin.backup(target)
                target.execute(
                    "UPDATE diary_entries SET scope='other' WHERE scope='bench' AND CAST(substr(session_id,9) AS INTEGER)>=?",
                    (args.scope_cap,),
                )
                target.execute(
                    "UPDATE conversations SET scope='other' WHERE scope='bench' AND CAST(substr(session_id,9) AS INTEGER)>=?",
                    (args.scope_cap,),
                )
        source_path = copy_path
    store = ConversationStore(source_path)
    vector_path = folder / (
        "vectors-cold-new.sqlite3" if args.cold_new else "vectors.sqlite3"
    )
    if args.binary:
        binary_path = folder / "vectors-safe.sqlite3"
        migration_start = time.perf_counter()
        if not binary_path.exists():
            result["migration"] = migrate_json_cache(
                vector_path, binary_path, offline=True
            )
        result["migration_seconds"] = time.perf_counter() - migration_start
        result["binary_implementation"] = "versioned-float64-sha256-repair"
        vector_path = binary_path
    index = TimedIndex(vector_path)
    texts = [
        "발표 연습을 하며 질문에 답하는 순서를 점검했어.",
        "점심으로 국수를 먹었어.",
        "공원에서 산책하며 주변 풍경을 봤어.",
        "자동차 정비소에서 타이어를 교체했어.",
        "도서관에서 소설책을 빌려 읽었어.",
        "수학 시험 문제를 풀며 공부했어.",
        "강아지 예방접종을 예약했어.",
        "주말에 가족과 영화를 봤어.",
    ]

    def record(i):
        scope, registry = ("other", "reg") if i >= args.size else ("bench", "reg")
        sid, eid = f"session-{i}", f"entry-{i}"
        text = f"[PERSON_{1 + i % 4:03d}]과 {texts[(i // 4) % 8]}"
        source_id = fingerprint([scope, registry, sid, "diary", eid])
        chunk = fingerprint([source_id, text])
        return scope, registry, sid, eid, text, chunk

    if args.prepare:
        with store.transaction() as db:
            assert not db.execute("SELECT 1 FROM conversations LIMIT 1").fetchone(), (
                "Use fresh folder"
            )
        total = args.size + max(10, args.size // 100)
        # Fixed short repeated texts are intentional stress fixtures. Every DB row
        # has a distinct source/ID; E5 preparation reuses each identical passage.
        proto_vectors = {}
        start = time.perf_counter()
        for i in range(32):
            text = record(i)[4]
            proto_vectors[text] = encoder.embed(text)
        result["preparation_unique_e5_calls"] = len(proto_vectors)
        result["preparation_e5_ms"] = (time.perf_counter() - start) * 1000
        with store.transaction(write=True) as db, index.connect() as vdb:
            rows, diaries, vectors = [], [], []
            for i in range(total):
                scope, registry, sid, eid, text, chunk = record(i)
                rows.append(
                    (
                        scope,
                        sid,
                        "create-" + sid,
                        "{}",
                        "closed",
                        1,
                        "2026-01-01T00:00:00+00:00",
                        "2026-01-01T00:00:00+00:00",
                        registry,
                    )
                )
                diaries.append(
                    (
                        scope,
                        eid,
                        sid,
                        "draft-" + sid,
                        text,
                        "[]",
                        "2026-01-01T00:00:00+00:00",
                        "{}",
                        1,
                    )
                )
                vectors.append(
                    (encoder.identity, chunk, canonical_json(proto_vectors[text]))
                )
                if len(rows) == 500 or i == total - 1:
                    db.executemany(
                        "INSERT INTO conversations(scope,session_id,creation_request_id,creation_response,status,revision,created_at,updated_at,registry_id) VALUES (?,?,?,?,?,?,?,?,?)",
                        rows,
                    )
                    db.executemany(
                        "INSERT INTO diary_entries(scope,entry_id,session_id,draft_id,masked_text,sources,created_at,memory_versions,conversation_revision) VALUES (?,?,?,?,?,?,?,?,?)",
                        diaries,
                    )
                    vdb.executemany(
                        "INSERT INTO memory_vectors VALUES (?,?,?)", vectors
                    )
                    rows.clear()
                    diaries.clear()
                    vectors.clear()
            db.execute(
                "UPDATE conversations SET memory_excluded=1 WHERE scope='bench' AND CAST(substr(session_id,9) AS INTEGER)%100=99"
            )
        result["preparation_total_rows"] = total
        result["preparation_note"] = (
            "Bulk fixture preparation bypasses save hooks; 32 real E5 passage vectors reused for identical texts. Not 100k live document inference."
        )

    # Conditions only change the derived vector cache, never the sources.
    if args.state == "cold":
        with index.connect() as db:
            db.execute(
                "DELETE FROM memory_vectors WHERE model_id=?", (encoder.identity,)
            )
    elif args.state == "partial":
        missing_ids = [record(i)[5] for i in range(max(1, args.size // 100))]
        with index.connect() as db:
            for start in range(0, len(missing_ids), 800):
                batch = missing_ids[start : start + 800]
                placeholders = ",".join("?" for _ in batch)
                db.execute(
                    f"DELETE FROM memory_vectors WHERE model_id=? AND chunk_id IN ({placeholders})",
                    (encoder.identity, *batch),
                )
        result["missing_vectors_before_query"] = len(missing_ids)

    code = textwrap.dedent(inspect.getsource(ConversationMemory.retrieve))
    probes = [
        (
            "        sources = self.store.memory_sources(scope, registry_id)",
            "source_read",
        ),
        (
            "        permitted_sources = [s for s in sources if memory_allowed(s, rules)]",
            "policy_and_chunk_filter",
        ),
        ("        model_id = self.embedder.identity", "cache_read_json"),
        ("        missing = {}", "missing_document_embeddings"),
        ("        self.index.put(model_id, missing)", "cache_write"),
        (
            "        query = unit_vector(self.embedder.embed_query(query_text))",
            "query_embedding",
        ),
        (
            "        dense = self.index.nearest(model_id, query, vectors, 20)",
            "dense_search",
        ),
        ("        query_terms = terms(query_text)", "lexical_and_fusion"),
        ("        selected, seen, size = [], set(), 0", "final_selection"),
    ]
    for anchor, label in probes:
        assert code.count(anchor) == 1, anchor
        indent = anchor[: len(anchor) - len(anchor.lstrip())]
        code = code.replace(anchor, indent + f'self._meter.mark("{label}")\n' + anchor)
    ns = {}
    exec(
        compile(code, "<phase-probed-production-retrieve>", "exec"), module.__dict__, ns
    )

    class ProbedMemory(ConversationMemory):
        retrieve = ns["retrieve"]

    memory = ProbedMemory(store, Counting(), index)
    queries = [
        "지난 발표 연습을 기억해?",
        "식사한 일을 기억해?",
        "수학 시험 공부를 기억해?",
        "공원에서 산책했던 일을 기억해?",
    ]
    permitted = {f"[PERSON_{i:03d}]" for i in range(1, 5)}
    for repeat in range(args.repeat):
        gc.collect()
        before_ram = ram()
        for k in peak:
            peak[k] = max(peak[k], before_ram[k])
        memory._meter = Meter()
        start = time.perf_counter()
        calls_before = doc_calls[0]
        query = queries[repeat % len(queries)]
        if args.state == "selective":
            query = "[PERSON_001]과 " + query
        selected, status = memory.retrieve("bench", "reg", query, [], permitted)
        elapsed = (time.perf_counter() - start) * 1000
        times = memory._meter.finish()
        m = ram()
        count = index.compared
        row = {
            "iteration": repeat,
            "query": query,
            "total_ms": elapsed,
            "phases_ms": times,
            "dot_ms": index.dot_ms,
            "dense_sort_ms": index.sort_ms,
            "compared_vectors": count,
            "scope_records": min(args.size, args.scope_cap)
            if args.scope_cap is not None
            else args.size,
            "global_records": args.size + max(10, args.size // 100),
            "new_document_embeddings": doc_calls[0] - calls_before,
            "selected_count": len(selected),
            "status": status,
            "rss_before_bytes": before_ram["rss"],
            "rss_after_bytes": m["rss"],
            "process_peak_bytes": dict(peak),
            "selected_ids": [s["source_id"] for s in selected],
        }
        assert all(s["session_id"].startswith("session-") for s in selected)
        samples.append(row)
        checkpoint()
        print(
            args.size,
            args.state,
            repeat,
            round(elapsed, 1),
            "ms",
            count,
            "vectors",
            round(m["rss"] / 2**20),
            "MiB",
            flush=True,
        )
    result["database_bytes"] = {
        p.name: p.stat().st_size for p in folder.glob("*.sqlite3")
    }
    result["median_ms"] = statistics.median(s["total_ms"] for s in samples)
    result["p95_ms"] = sorted(s["total_ms"] for s in samples)[
        max(0, math.ceil(0.95 * len(samples)) - 1)
    ]
    result["peak_bytes"] = peak
    result["limitations"] = [
        "Short repeated synthetic passage templates, not real diary diversity or quality recall.",
        "Bulk preparation is not storage throughput; actual save path was measured separately.",
        "Process RAM sampled every 40ms; brief peaks can be missed; OS page cache not included.",
        "Restart is a fresh Python/model process, not OS disk-cache flush.",
        "No external LLM or Android device execution.",
    ]
    checkpoint()
    stopping.set()
    print("RESULT", result_path, flush=True)


if __name__ == "__main__":
    main()
