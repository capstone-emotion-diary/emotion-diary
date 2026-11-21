"""Measure local target profiles separately from server memory records."""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.repo / "ai"))
    from privacy_memory.semantic import E5Embedder
    from privmask.local import LocalStore
    from privmask.retrieval import CandidateRetriever

    args.out.mkdir(exist_ok=True, parents=True)
    model = E5Embedder(args.model)
    calls = {"document": 0, "query": 0}

    class Count:
        identity = model.identity

        def embed(self, text):
            calls["document"] += 1
            return model.embed(text)

        def embed_query(self, text):
            calls["query"] += 1
            return model.embed_query(text)

    result = []
    labels = [
        "대학 친구",
        "회사 동료",
        "동네 친구",
        "운동 모임",
        "고등학교 친구",
        "동아리 선배",
        "여행 모임",
        "온라인 친구",
    ]
    for size in [100, 1000, 10000]:
        path = args.out / f"profiles-{size}.sqlite3"
        if path.exists():
            raise RuntimeError("Use fresh local profile output folder")
        store = LocalStore(path)
        try:
            with store.transaction():
                store.db.executemany(
                    "INSERT INTO entities VALUES (?,?,?,?,?,?,?,?)",
                    [
                        (
                            "bench",
                            f"entity-{i}",
                            "PERSON",
                            "김민수",
                            None,
                            f"[PERSON_{i + 1:03d}]",
                            "confirmed",
                            labels[i % 8],
                        )
                        for i in range(size)
                    ],
                )
                store.db.executemany(
                    "INSERT INTO aliases VALUES (?,?,?,?)",
                    [
                        ("bench", f"entity-{i}", "김민수", "user_confirmed")
                        for i in range(size)
                    ],
                )
                store.db.executemany(
                    "INSERT INTO link_observations VALUES (?,?,?,?,?,?,?,?)",
                    [
                        (
                            "bench",
                            f"request-{i}",
                            "m1",
                            f"entity-{i}",
                            "past",
                            "김민수",
                            "함께 졸업작품을 준비했다.",
                            "confirmed",
                        )
                        for i in range(size)
                    ],
                )
            retriever = CandidateRetriever(Count())
            before = dict(calls)
            samples = []
            for repeat in range(4):
                started = time.perf_counter()
                found = retriever.search(
                    store,
                    "bench",
                    SimpleNamespace(type="PERSON", surface="민수"),
                    "같이 졸업작품을 했던 민수",
                    "now",
                )
                samples.append((time.perf_counter() - started) * 1000)
            item = {
                "target_profiles": size,
                "cold_ms": samples[0],
                "warm_ms": samples[1:],
                "warm_median_ms": statistics.median(samples[1:]),
                "document_calls": calls["document"] - before["document"],
                "query_calls": calls["query"] - before["query"],
                "candidate_count": len(found["candidates"]),
                "db_bytes": path.stat().st_size,
            }
            result.append(item)
            print(json.dumps(item), flush=True)
        finally:
            store.close()
    (args.out / "results.json").write_text(
        json.dumps(
            {
                "measurements": result,
                "limitations": [
                    "Same name repeated with 8 labels; only 8 unique profile documents. This is cached-profile/SQL scaling, not diverse new-profile E5 throughput or linking accuracy.",
                    "Target counts are independent from server record counts.",
                    "No Qwen identity decision or mobile device execution.",
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
