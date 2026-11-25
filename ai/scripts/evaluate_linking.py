"""정답 멘션으로 실제 E5 + 로컬 LLM 연결 품질·지연을 측정한다. 가짜 모델 대체 없음."""

import argparse
import json
import math
import statistics
import tempfile
import time
import uuid
from copy import copy
from pathlib import Path
from unittest.mock import patch

from privacy_memory.semantic import E5Embedder
from privmask.cli import output
from privmask.link_wire import FORMATS
from privmask.linking import DEFAULT_LINK_FORMAT, ContextResolver, LocalLinkJudge
from privmask.local import LocalStore, MaskingEngine
from privmask.ner import explicit_mentions
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever


def summarize(results):
    """Case-level metrics: extra abstentions never count as exact answers."""
    completed = [r for r in results if "error" not in r]
    automatic = [r for r in completed if r["payload"] is not None]
    held = [r for r in completed if r["pending"]]
    durations = sorted(r["elapsed_seconds"] for r in results)
    total = len(results)
    return {
        "automatic_cases": len(automatic),
        "correct_automatic_cases": sum(r["correct"] for r in automatic),
        "incorrect_automatic_cases": sum(not r["correct"] for r in automatic),
        "held_cases": len(held),
        "correct_held_cases": sum(r["correct"] for r in held),
        "additional_confirmation_cases": sum(
            r["expected_fully_resolved"] for r in held
        ),
        "automatic_case_rate": len(automatic) / total if total else None,
        "automatic_case_accuracy": (
            sum(r["correct"] for r in automatic) / len(automatic) if automatic else None
        ),
        "latency_seconds_p50": statistics.median(durations) if durations else None,
        "latency_seconds_p95": durations[math.ceil(0.95 * total) - 1]
        if total
        else None,
    }


class AnnotatedDetector:
    source = "human_annotated_spans"

    def __init__(self, mentions):
        self.mentions = mentions

    def detect(self, text):
        spans, cursor = [], 0
        for item in self.mentions:
            surface = item["surface"]
            start = text.index(surface, cursor)
            cursor = start + len(surface)
            spans.append((item["type"], start, cursor))
        return explicit_mentions(text, spans)


class RecordingJudge:
    """평가 보고서 전용. 운영 경로에는 원문·모델 출력 로깅을 추가하지 않는다."""

    def __init__(self, judge):
        self.judge = judge
        self.identity = judge.identity
        self.bundle = None
        self.result = None

    def decide(self, bundle):
        self.bundle = bundle
        self.result = self.judge.decide(bundle)
        return self.result


def evaluate(cases, resolver, *, include_traces=False):
    results = []
    resolver = copy(resolver)
    recorder = RecordingJudge(resolver.judge)
    resolver.judge = recorder
    for case in cases:
        with tempfile.TemporaryDirectory() as temporary:
            store = LocalStore(str(Path(temporary) / "local.sqlite3"))
            try:
                ids = {}
                for entity in case["entities"]:
                    # Hold opaque IDs and tie ordering fixed when comparing prompts.
                    fixture_id = uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"link-evaluation/{case['id']}/{entity['key']}",
                    )
                    with patch("privmask.local.uuid.uuid4", return_value=fixture_id):
                        row = store.register(
                            "evaluation",
                            entity["type"],
                            entity["canonical"],
                            entity.get("label", ""),
                            entity.get("aliases", []),
                        )
                    ids[entity["key"]] = row["entity_id"]
                engine = MaskingEngine(store, "evaluation")
                started = time.perf_counter()
                recorder.bundle = recorder.result = None
                try:
                    prepared = engine.prepare(
                        case["id"],
                        case["text"],
                        AnnotatedDetector(case["mentions"]),
                        resolver=resolver,
                    )
                except PrivacyError as error:
                    failure = {
                        "id": case["id"],
                        "correct": False,
                        "error": error.code,
                        "elapsed_seconds": round(time.perf_counter() - started, 4),
                    }
                    if include_traces:
                        failure.update(
                            judge_input=recorder.bundle, judge_output=recorder.result
                        )
                    results.append(failure)
                    continue
                plans = prepared["mentions"]
                expected = case["expected"]
                if len(plans) != len(expected):
                    correct = False
                else:
                    # 새 그룹의 발급 ID 자체보다 사람이 정한 동일성 분할을 비교한다.
                    assigned = []
                    correct = True
                    for plan, target in zip(plans, expected):
                        if target is None:
                            correct &= plan["action"] is None
                            assigned.append(None)
                        elif target in ids:
                            correct &= (
                                plan["action"] == "select_existing"
                                and plan["entity_id"] == ids[target]
                            )
                            assigned.append(plan.get("entity_id"))
                        else:
                            correct &= plan["action"] == "create_new"
                            assigned.append(
                                "new:" + plan.get("new_group", plan["mention_id"])
                            )
                    for i in range(len(expected)):
                        for j in range(i):
                            if expected[i] is not None and expected[j] is not None:
                                correct &= (expected[i] == expected[j]) == (
                                    assigned[i] == assigned[j]
                                )
                payload = (
                    engine.finalize(case["id"]) if not prepared["pending"] else None
                )
                if payload is not None:
                    assert engine.roundtrip(case["id"]) == case["text"]
                results.append(
                    {
                        "id": case["id"],
                        "correct": bool(correct),
                        "elapsed_seconds": round(time.perf_counter() - started, 4),
                        "pending": len(prepared["pending"]),
                        "prepared": prepared,
                        "payload": payload,
                        "expected_fully_resolved": all(v is not None for v in expected),
                    }
                )
                if include_traces:
                    results[-1].update(
                        judge_input=recorder.bundle, judge_output=recorder.result
                    )
            finally:
                store.close()
    return {
        "cases": results,
        "correct": sum(r["correct"] for r in results),
        "total": len(results),
        "errors": sum("error" in r for r in results),
        "resolver": resolver.identity,
        "metrics": summarize(results),
        "note": "실제 모델 결과. 사람 지정 span 사용: 탐지 정확도나 Android 성능 평가는 아님",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="evaluation/linking-cases.json")
    parser.add_argument("--e5-dir", required=True)
    parser.add_argument("--e5-file", default="model_qint8_avx512_vnni.onnx")
    parser.add_argument("--model-url", default="http://127.0.0.1:8081/v1")
    parser.add_argument("--model", default="Qwen3-1.7B-Q4_K_M")
    parser.add_argument("--model-revision", required=True)
    parser.add_argument("--wire-format", choices=FORMATS, default=DEFAULT_LINK_FORMAT)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--out", required=True, help="원문 포함: 로컬 전용 출력 경로")
    parser.add_argument(
        "--include-traces",
        action="store_true",
        help="합성 평가용 원문/모델 출력을 로컬 보고서에 기록",
    )
    args = parser.parse_args()
    started = time.perf_counter()
    embedder = E5Embedder(args.e5_dir, model_file=args.e5_file)
    resolver = ContextResolver(
        CandidateRetriever(embedder, args.top_k),
        LocalLinkJudge(
            args.model_url,
            args.model,
            model_revision=args.model_revision,
            wire_format=args.wire_format,
        ),
    )
    report = evaluate(
        json.loads(Path(args.cases).read_text(encoding="utf-8")),
        resolver,
        include_traces=args.include_traces,
    )
    report["total_with_embedding_load_seconds"] = round(
        time.perf_counter() - started, 4
    )
    report["wire_format"] = args.wire_format
    report["model_revision"] = args.model_revision
    report["encoder_identity"] = embedder.identity
    output(report, args.out)


if __name__ == "__main__":
    main()
