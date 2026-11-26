"""Measure candidate retrieval across a named profile addition and correction.

Run this file with PYTHONPATH pointing at the ai/ tree to evaluate. The same
driver can therefore measure a clean baseline and the implementation with the
same local E5 weights. Only the synthetic records below enter the database.
"""

import argparse
import hashlib
import json
import math
import platform
import statistics
import tempfile
import time
import uuid
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

import onnxruntime as ort

from privacy_memory.semantic import E5Embedder
from privmask.detection import Mention, ReviewedDetector
from privmask.linking import ContextResolver
from privmask.local import LocalStore, MaskingEngine
from privmask.observations import observation_context
from privmask.retrieval import CandidateRetriever

SCOPE = "relation-benchmark"
PROFILES = (
    ("한예린", "대학 친구", ["예린"]),
    ("정예린", "대학 친구", ["예린"]),
    ("서예린", "고등학교 동창", ["예린"]),
    ("임해솔", "연구실 선배", []),
    ("강지후", "옆집 이웃", []),
)
UPDATES = {
    "initial": None,
    "added": "한예린은 내 회사 동료이기도 해.",
    "corrected": "한예린은 내 대학 친구가 아니라 고등학교 친구야.",
}
QUERIES = {
    "high_school": "오늘 고등학교 친구 예린이와 점심을 먹었다.",
    "university": "오늘 대학 친구 예린이와 점심을 먹었다.",
    "work": "오늘 회사 동료 예린이와 점심을 먹었다.",
    "neutral": "오늘 예린이와 점심을 먹었다.",
}
FRESH_HIGH_SCHOOL_QUERIES = {
    "initial": QUERIES["high_school"],
    "added": "기차역에서 고등학교 친구 예린이를 만났다.",
    "corrected": "어제 고등학교 친구 예린이와 산책했다.",
}


def milliseconds(start):
    return (time.perf_counter_ns() - start) / 1e6


def summarize(samples):
    ordered = sorted(samples)
    return {
        "n": len(samples),
        "median_ms": round(statistics.median(ordered), 3),
        "p95_ms": round(ordered[math.ceil(len(ordered) * 0.95) - 1], 3),
        "samples_ms": [round(t, 4) for t in samples],
    }


def seed(store):
    for name, label, aliases in PROFILES:
        entity_id = uuid.uuid5(uuid.NAMESPACE_URL, SCOPE + "/" + name)
        with patch("privmask.local.uuid.uuid4", return_value=entity_id):
            store.register(SCOPE, "PERSON", name, label, aliases)


class CountedE5:
    def __init__(self, model):
        self.model = model
        self.identity = model.identity
        self.queries = 0
        self.passages = 0

    def embed_query(self, text):
        self.queries += 1
        return self.model.embed_query(text)

    def embed(self, text):
        self.passages += 1
        return self.model.embed(text)


class RequestConfirmation:
    identity = "synthetic-abstention"

    def decide(self, bundle):
        return {
            "decisions": [
                {
                    "mention_id": m["mention_id"],
                    "action": "unresolved",
                    "target": "",
                    "evidence": "",
                }
                for m in bundle["mentions"]
            ]
        }


def finalize_edit(store, retriever, step, text):
    # Exercise the production candidate/observation path, then manually confirm
    # the identity to isolate writes and search from NER/Qwen accuracy.
    engine = MaskingEngine(store, SCOPE)
    detector = ReviewedDetector(
        [{"sentence_id": "s1", "surface": "한예린", "type": "PERSON"}], step
    )
    request = engine.prepare(
        step,
        text,
        detector,
        resolver=ContextResolver(retriever, RequestConfirmation()),
        session_id="profile-edit-" + step,
    )
    target = store.candidates(SCOPE, "PERSON", "한예린")
    assert len(target) == len(request["pending"]) == 1
    confirmation = {
        "request_id": step,
        "local_fingerprint": request["local_fingerprint"],
        "decisions": [
            {
                "mention_id": request["pending"][0]["mention_id"],
                "action": "select_existing",
                "entity_id": target[0]["entity_id"],
            }
        ],
    }
    start = time.perf_counter_ns()
    payload = engine.finalize(step, confirmation)
    elapsed = milliseconds(start)
    assert "한예린" not in payload["masked_text"]
    assert engine.roundtrip(step) == text
    return elapsed


def retrieve(retriever, store, text):
    start_index = text.index("예린")
    mention = Mention("m1", "PERSON", "예린", start_index, start_index + 2, "benchmark")
    start = time.perf_counter_ns()
    context = observation_context(text, mention.start, mention.end)
    result = retriever.search(store, SCOPE, mention, context, "next-session")
    return result["candidates"], milliseconds(start)


def measure(encoder, directory, iterations, fresh_queries=False):
    counted = CountedE5(encoder)
    retriever = CandidateRetriever(counted, top_k=5)
    durations = defaultdict(lambda: defaultdict(list))
    stages = {}
    # The E5 session has been loaded and warmed before entering any timed block.
    for i in range(iterations):
        store = LocalStore(str(directory / f"trial-{i}.sqlite3"))
        try:
            seed(store)
            for step, update in UPDATES.items():
                times = durations[step]
                if update:
                    times["finalize"].append(
                        finalize_edit(store, retriever, step, update)
                    )
                ledger = {}
                queries = dict(QUERIES)
                if fresh_queries:
                    queries["high_school"] = FRESH_HIGH_SCHOOL_QUERIES[step]
                for key, text in queries.items():
                    queries_before, passages_before = counted.queries, counted.passages
                    rows, elapsed = retrieve(retriever, store, text)
                    if key == "high_school":
                        times["first_high_school_query"].append(elapsed)
                        first_calls = {
                            "query": counted.queries - queries_before,
                            "passage": counted.passages - passages_before,
                        }
                    ledger[key] = [
                        [r["canonical"], round(r["semantic_similarity"], 6)]
                        for r in rows
                    ]
                    if key == "high_school":
                        han = next(row for row in rows if row["canonical"] == "한예린")
                        active_label = han["label"]
                        available_contexts = han["contexts"]
                for text in queries.values():
                    _, elapsed = retrieve(retriever, store, text)
                    times["cached_query"].append(elapsed)
                snapshot = {
                    "han_candidate_label": active_label,
                    "han_contexts_for_high_school_query": available_contexts,
                    "e5_invocations_in_first_high_school_query": first_calls,
                    "ranked_candidates_and_cosines": ledger,
                }
                if i and stages[step] != snapshot:
                    raise ValueError(
                        f"candidate outputs changed between trials: {step}"
                    )
                stages[step] = snapshot
        finally:
            store.close()
    for step, stage in stages.items():
        stage["latency"] = {k: summarize(v) for k, v in durations[step].items()}
    return stages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument(
        "--fresh-queries",
        action="store_true",
        help="Use an unseen first query after each edit.",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("iterations must be positive")
    encoder = E5Embedder(args.model_dir, model_file="model.onnx")
    encoder.embed_query("예열")
    encoder.embed("예열")
    with tempfile.TemporaryDirectory() as tmp:
        stages = measure(encoder, Path(tmp), args.iterations, args.fresh_queries)
    report = {
        "fixture": {"profiles": PROFILES, "updates": UPDATES, "queries": QUERIES},
        "iterations": args.iterations,
        "encoder": encoder.identity,
        "providers": encoder.session.get_providers(),
        "intra_op_threads": encoder.session.get_session_options().intra_op_num_threads,
        "onnxruntime": ort.__version__,
        "platform": platform.platform(),
        "model_sha256": json.loads(
            (args.model_dir / "manifest.json").read_text("utf-8")
        )["files_sha256"]["model.onnx"],
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "stages": stages,
    }
    if args.fresh_queries:
        report["fixture"]["first_high_school_queries"] = FRESH_HIGH_SCHOOL_QUERIES
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )


if __name__ == "__main__":
    main()
