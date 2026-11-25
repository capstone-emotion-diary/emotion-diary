"""Paired CPU-only E5 retrieval ablation; run from ai/ with python -m benchmark.retrieval_scaling."""

import argparse
import hashlib
import json
import os
import platform
import statistics
import tempfile
import time
import uuid
from pathlib import Path
from unittest.mock import patch

from privacy_memory.semantic import E5Embedder
from privmask.detection import Mention
from privmask.local import LocalStore
from privmask.observations import observation_context
from privmask.protocol import fingerprint
from privmask.retrieval import CandidateRetriever

PEOPLE = [
    ("최은채", "수영 코치"),
    ("강지후", "옆집 이웃"),
    ("오세린", "등산 친구"),
    ("임해솔", "연구실 선배"),
    ("한예린", "대학 친구"),
]
SCOPE = "synthetic-e5-scale"
SESSION = "benchmark"


def stable_id(name):
    return uuid.uuid5(uuid.NAMESPACE_URL, "identity-benchmark/" + name)


def workload(count):
    text = (
        "오늘 "
        + ", ".join(f"{role} {name}" for name, role in PEOPLE[:count])
        + "와 점심을 먹었다"
    )
    result = []
    for index, (name, _) in enumerate(PEOPLE[:count], 1):
        start = text.index(name)
        mention = Mention(
            f"m{index}", "PERSON", name, start, start + len(name), "synthetic"
        )
        result.append((mention, observation_context(text, mention.start, mention.end)))
    return result


def seed(store, size):
    people = PEOPLE + [
        (f"연구참여자{i:03d}", PEOPLE[i % len(PEOPLE)][1])
        for i in range(size - len(PEOPLE))
    ]
    for name, role in people:
        with patch("privmask.local.uuid.uuid4", return_value=stable_id(name)):
            store.register(SCOPE, "PERSON", name, role)


class EncoderCounts:
    def __init__(self, encoder):
        self.encoder = encoder
        self.identity = encoder.identity
        self.passages = self.queries = 0

    def embed(self, text):
        self.passages += 1
        return self.encoder.embed(text)

    def embed_query(self, text):
        self.queries += 1
        return self.encoder.embed_query(text)


class RequestRetriever(CandidateRetriever):
    """One instance per request. Only the exact passage string/scope of this encoder is shared."""

    def __init__(self, encoder, enable_memo):
        super().__init__(encoder, top_k=5)
        self.memo = {} if enable_memo else None
        self.passage_lookups = self.memo_hits = 0

    def _vector(self, store, scope, text, query=False):
        if query:
            return super()._vector(store, scope, text, query=True)
        if self.memo is not None and (scope, text) in self.memo:
            self.memo_hits += 1
            return self.memo[scope, text]
        self.passage_lookups += 1
        vector = super()._vector(store, scope, text)
        if self.memo is not None:
            self.memo[scope, text] = vector
        return vector


def request(store, encoder, mentions, enable_memo):
    counted = EncoderCounts(encoder)
    retriever = RequestRetriever(counted, enable_memo)
    start = time.perf_counter_ns()
    found = [
        retriever.search(store, SCOPE, mention, context, SESSION)
        for mention, context in mentions
    ]
    elapsed = (time.perf_counter_ns() - start) / 1e6
    return found, {
        "elapsed_ms": elapsed,
        "passage_sqlite_lookups": retriever.passage_lookups,
        "passage_memo_hits": retriever.memo_hits,
        "retained_passages": len(retriever.memo) if enable_memo else 0,
        "e5_passages": counted.passages,
        "e5_queries": counted.queries,
    }


def measure(encoder, size, iterations, directory):
    empty, warm, trial = [
        LocalStore(str(directory / f"{n}-{size}.sqlite3"))
        for n in ("empty", "warm", "trial")
    ]
    samples = []
    references = {}
    try:
        seed(empty, size)
        for count in (1, 3):
            mentions = workload(count)
            query_keys = [
                (
                    SCOPE,
                    fingerprint(
                        [SCOPE, encoder.identity, True, f"이름: {m.surface}. 문맥: {c}"]
                    ),
                )
                for m, c in mentions
            ]
            empty.db.backup(warm.db)
            reference, _ = request(warm, encoder, mentions, False)
            expected_ids = [stable_id(m.surface).hex for m, _ in mentions]
            ranked_ids = [
                [c["entity_id"] for c in row["candidates"]] for row in reference
            ]
            if [ids[0] for ids in ranked_ids] != expected_ids:
                raise ValueError("Seeded exact-name targets missing at rank 1")
            ref_hash = fingerprint(reference)
            references[str(count)] = {
                "fingerprint": ref_hash,
                "gold_ids": expected_ids,
                "top5": ranked_ids,
            }
            for rep in range(iterations):
                for cache in ("cold", "passages_warm", "warm"):
                    for memo in (False, True) if rep % 2 == 0 else (True, False):
                        (empty if cache == "cold" else warm).db.backup(trial.db)
                        if cache == "passages_warm":
                            trial.db.executemany(
                                "DELETE FROM link_vectors WHERE scope=? AND cache_key=?",
                                query_keys,
                            )
                        result, sample = request(trial, encoder, mentions, memo)
                        delta = max(
                            abs(a["semantic_similarity"] - b["semantic_similarity"])
                            for rr, ref in zip(result, reference, strict=True)
                            for a, b in zip(
                                rr["candidates"], ref["candidates"], strict=True
                            )
                        )
                        actual = fingerprint(result)
                        if actual != ref_hash or delta != 0:
                            raise ValueError(
                                "Candidate ordering, scores or metadata changed"
                            )
                        samples.append(
                            dict(
                                sample,
                                mentions=count,
                                cache=cache,
                                memo=memo,
                                trial=rep + 1,
                                candidate_sha256=actual,
                                max_score_difference=delta,
                            )
                        )
    finally:
        for db in (empty, warm, trial):
            db.close()
    medians = []
    for count in (1, 3):
        for cache in ("cold", "passages_warm", "warm"):
            pair = {}
            for memo in (False, True):
                rows = [
                    s
                    for s in samples
                    if s["mentions"] == count
                    and s["cache"] == cache
                    and s["memo"] == memo
                ]
                pair["memo" if memo else "baseline"] = statistics.median(
                    s["elapsed_ms"] for s in rows
                )
            medians.append(dict(mentions=count, cache=cache, p50_ms=pair))
    return {
        "registry_size": size,
        "references": references,
        "medians": medians,
        "samples": samples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--e5-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sizes", nargs="+", type=int, default=[5, 50, 100])
    parser.add_argument("--iterations", type=int, default=3)
    args = parser.parse_args()
    if min(args.sizes) < len(PEOPLE) or args.iterations < 1:
        parser.error(
            "At least five registered identities and one timed repetition are required"
        )
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        if not kernel.SetPriorityClass(
            kernel.GetCurrentProcess(), 0x40
        ):  # IDLE_PRIORITY_CLASS
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.nice(15)
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[name] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    import onnxruntime as ort

    session = ort.InferenceSession

    def one_cpu(*args, sess_options, providers):
        if providers != ["CPUExecutionProvider"]:
            raise ValueError("CPU-only experiment")
        sess_options.intra_op_num_threads = sess_options.inter_op_num_threads = 1
        sess_options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        return session(*args, sess_options=sess_options, providers=providers)

    with patch.object(ort, "InferenceSession", one_cpu):
        encoder = E5Embedder(args.e5_dir, model_file="model.onnx", device="cpu")
    encoder.embed_query("예열")
    encoder.embed("예열")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "scope": "CandidateRetriever.search on annotated synthetic mentions, real SQLite files, no NER/Qwen/Android bridge",
        "model_cache": "E5 weights resident in all timed trials; cold/warm refer to persisted vectors only",
        "corpus": "Five named profiles then numbered distractors with reused roles. No stored observations; one passage per profile. Top-5 includes exact name matches by policy.",
        "encoder_identity": encoder.identity,
        "provider": encoder.session.get_providers(),
        "onnxruntime": ort.__version__,
        "cpu_threads": 1,
        "process_priority": "idle/nice+15",
        "platform": platform.platform(),
        "cpu": platform.processor(),
        "iterations": args.iterations,
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "groups": [],
    }
    with tempfile.TemporaryDirectory() as tmp:
        for size in args.sizes:
            report["groups"].append(measure(encoder, size, args.iterations, Path(tmp)))
            args.out.write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(f"{size} profiles completed", flush=True)


if __name__ == "__main__":
    main()
