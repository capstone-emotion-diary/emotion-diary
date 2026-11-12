"""Compare the mandatory lexical gate with semantic candidates using real E5."""

import argparse
import json
import math
import platform
import statistics
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest.mock import Mock


def percentile(values, p):
    return sorted(values)[max(0, math.ceil(len(values) * p) - 1)]


def source(text, number=0):
    return {
        "source_id": f"s-{number}",
        "session_id": f"session-{number}",
        "masked_text": text,
        "context_people": [],
        "turn_index": 1,
        "memory_revision": 1,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sizes", type=int, nargs="+", default=[10, 100, 1000])
    parser.add_argument("--repeat", type=int, default=10)
    args = parser.parse_args()
    sys.path.insert(0, str(args.repo / "ai"))
    import conversation.memory as current
    from conversation.context import topic_overlap
    from privacy_memory.semantic import E5Embedder
    from privmask.protocol import tokens_in

    # Baseline differs ONLY in the removed gate; both use the #17 fix.
    code = Path(current.__file__).read_text(encoding="utf-8")
    needle = '                and topic_overlap(query_text, c["masked_text"])'
    assert needle not in code
    anchor = "            if not chunks:\n"
    assert code.count(anchor) == 1
    code = code.replace(
        anchor,
        '            chunks = {i: c for i, c in chunks.items() if topic_overlap(query_text, c["masked_text"])}\n'
        + anchor,
    )
    baseline = types.ModuleType("conversation._gate_baseline")
    baseline.__package__ = "conversation"
    baseline.__dict__["topic_overlap"] = topic_overlap
    exec(compile(code, "<mandatory-gate-baseline>", "exec"), baseline.__dict__)

    started = time.perf_counter()
    model = E5Embedder(args.model)
    loading = time.perf_counter() - started

    class Counting:
        identity = model.identity

        def __init__(self):
            self.documents = self.queries = 0

        def embed(self, text):
            self.documents += 1
            return model.embed(text)

        def embed_query(self, text):
            self.queries += 1
            return model.embed_query(text)

    model.embed_query("속도 측정 준비")
    model.embed("속도 측정 준비")
    pairs = [
        ("synonym", "점심을 먹었어.", "식사한 일을 기억해?", True),
        ("synonym", "자동차를 고쳤어.", "차량 수리한 일을 기억해?", True),
        (
            "synonym",
            "병원에서 진료를 받았어.",
            "의사에게 검진받았던 일을 기억해?",
            True,
        ),
        ("synonym", "친구에게 선물을 줬어.", "벗에게 준 기념품을 기억해?", True),
        (
            "synonym",
            "회사에서 퇴근했어.",
            "직장에서 일을 마치고 돌아온 일을 기억해?",
            True,
        ),
        ("inflection", "공원에서 산책했어.", "공원을 산책했던 일을 기억해?", True),
        (
            "inflection",
            "도서관에서 공부했어.",
            "도서관에서 공부하던 일을 기억해?",
            True,
        ),
        ("inflection", "발표를 연습했어.", "발표 연습했던 일을 기억해?", True),
        ("same_words", "친구와 점심을 먹었어.", "친구와 점심 먹은 일을 기억해?", True),
        (
            "omitted_person",
            "[PERSON_001]과 점심을 먹었어.",
            "식사한 일을 기억해?",
            True,
        ),
        (
            "omitted_person",
            "[PERSON_001]과 영화를 봤어.",
            "영화 봤던 일을 기억해?",
            True,
        ),
        (
            "omitted_person",
            "[PERSON_001]과 발표를 연습했어.",
            "발표 연습했던 일을 기억해?",
            True,
        ),
        ("unrelated", "수학 시험을 봤어.", "식사한 일을 기억해?", False),
        ("unrelated", "자동차를 고쳤어.", "점심에 먹은 메뉴를 기억해?", False),
        ("unrelated", "병원에서 진료를 받았어.", "영화 본 일을 기억해?", False),
        ("unrelated", "친구와 점심을 먹었어.", "주식 투자한 일을 기억해?", False),
        (
            "unrelated",
            "[PERSON_001]과 발표를 연습했어.",
            "[PERSON_001]과 자동차 수리한 일을 기억해?",
            False,
        ),
        (
            "unrelated",
            "[PERSON_001]과 점심을 먹었어.",
            "[PERSON_001]과 수학 시험을 본 일을 기억해?",
            False,
        ),
        (
            "shared_word_negative",
            "점심시간에 수학 시험을 봤어.",
            "점심에 먹은 음식은 뭐였지?",
            False,
        ),
        (
            "shared_word_negative",
            "병원 옆 카페에서 공부했어.",
            "병원에서 진료받은 일을 기억해?",
            False,
        ),
    ]
    quality = []
    performance = []
    with tempfile.TemporaryDirectory() as directory:
        directory = Path(directory)
        for number, (kind, past, query, expected) in enumerate(pairs):
            permitted = tokens_in(past) | tokens_in(query)
            turns = []
            if kind == "omitted_person":
                turns = [{"payload": {"masked_text": "[PERSON_001] 이야기를 할게."}}]
            vector = model.embed(past)
            query_vector = model.embed_query(query)
            similarity = sum(a * b for a, b in zip(vector, query_vector))
            row = {
                "kind": kind,
                "past": past,
                "query": query,
                "expected": expected,
                "surface_overlap": topic_overlap(past, query),
                "e5_similarity": similarity,
            }
            for label, module in [("before", baseline), ("after", current)]:
                store = Mock()
                store.memory_sources.return_value = [source(past)]
                embedder = Counting()
                index = current.SQLiteVectorIndex(
                    directory / f"quality-{number}-{label}.sqlite3"
                )
                memory = module.ConversationMemory(store, embedder, index)
                start = time.perf_counter()
                selected, status = memory.retrieve(
                    "user", "registry", query, turns, permitted
                )
                row[label] = {
                    "found": bool(selected),
                    "status": status,
                    "documents_embedded": embedder.documents,
                    "milliseconds": (time.perf_counter() - start) * 1000,
                }
            quality.append(row)
        print("Quality cases completed:", len(quality), flush=True)
        for size in args.sizes:
            # Fixed synthetic mixed corpus: 10% presentation records, 90% unrelated topics.
            texts = [
                "발표 연습을 하며 질문에 답하는 순서를 점검했다.",
                "저녁에 된장찌개를 요리해서 가족과 먹었다.",
                "공원에서 달리기를 하며 운동했다.",
                "자동차 정비소에서 타이어를 교체했다.",
                "도서관에서 소설책을 빌려 읽었다.",
                "친구의 생일 선물을 골라 포장했다.",
                "병원에서 정기 검진을 받았다.",
                "집에서 방을 청소하고 빨래를 했다.",
                "은행에서 적금을 개설했다.",
                "수학 문제를 풀고 시험 공부를 했다.",
            ]
            sources = [
                source(f"{texts[i % 10]} 활동 번호 {i}.", i) for i in range(size)
            ]
            for label, module in [("before", baseline), ("after", current)]:
                store = Mock()
                store.memory_sources.return_value = sources
                embedder = Counting()
                index = current.SQLiteVectorIndex(
                    directory / f"scale-{size}-{label}.sqlite3"
                )
                memory = module.ConversationMemory(store, embedder, index)
                start = time.perf_counter()
                selected, _ = memory.retrieve(
                    "user", "registry", "지난 발표 연습을 기억해?", [], set()
                )
                cold = (time.perf_counter() - start) * 1000
                cold_documents = embedder.documents
                samples = []
                for _ in range(args.repeat):
                    start = time.perf_counter()
                    memory.retrieve(
                        "user", "registry", "지난 발표 연습을 기억해?", [], set()
                    )
                    samples.append((time.perf_counter() - start) * 1000)
                performance.append(
                    {
                        "records": size,
                        "mode": label,
                        "cold_ms": cold,
                        "cold_samples": 1,
                        "cold_documents_embedded": cold_documents,
                        "warm_median_ms": statistics.median(samples),
                        "warm_p95_ms": percentile(samples, 0.95),
                        "warm_samples_ms": samples,
                        "warm_documents_embedded": embedder.documents - cold_documents,
                        "result_count": len(selected),
                    }
                )
                print(
                    "Scale completed:",
                    size,
                    label,
                    round(cold, 1),
                    "ms cold",
                    flush=True,
                )
    summary = {}
    for label in ["before", "after"]:
        positives = [r for r in quality if r["expected"]]
        negatives = [r for r in quality if not r["expected"]]
        summary[label] = {
            "positive_hits": sum(r[label]["found"] for r in positives),
            "positive_total": len(positives),
            "false_positives": sum(r[label]["found"] for r in negatives),
            "negative_total": len(negatives),
        }
    report = {
        "model_identity": model.identity,
        "model_load_seconds": loading,
        "platform": platform.platform(),
        "python": sys.version,
        "threshold": 0.84,
        "threads": 2,
        "summary": summary,
        "quality": quality,
        "performance": performance,
        "limits": [
            "Small handcrafted synthetic cases; not population accuracy.",
            "Fixture source provider excludes DB source-loading costs; real SQLite vector index used.",
            "Model load excluded from retrieval timings; query E5 execution included on every request.",
            "Cold timings have one sample per size/mode; warm timings repeat.",
            "No mobile hardware, Bedrock or answer-generation benchmark.",
        ],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
