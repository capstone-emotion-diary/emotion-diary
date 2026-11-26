"""Paired synthetic Korean masking evaluation on one local CUDA judge server."""

import argparse
import hashlib
import json
import math
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from unittest.mock import patch

from privacy_memory.semantic import E5Embedder
from privmask import local
from privmask.cli import output
from privmask.collision_review import CollisionReviewResolver
from privmask.linking import ContextResolver, LocalLinkJudge
from privmask.local import LocalStore, MaskingEngine
from privmask.ner import NERDetector, explicit_mentions
from privmask.protocol import TOKEN, PrivacyError, fingerprint
from privmask.retrieval import CandidateRetriever
from scripts.collision_review_experiment import policy_digest
from scripts.evaluate_gpu_holdout import (
    add_cuda_runtime_args,
    cuda_command,
    cuda_runtime_settings,
    wait_for_server,
)
from scripts.evaluate_linking import evaluate
from scripts.gpu_pacing import cuda_offload_evidence
from scripts.judge_contrast_experiment import ContrastJudge
from scripts.setup_model_benchmark import REFERENCE_Q4_SHA

FROZEN = "248686cb2f4103a18fb4e1441eaf919bd728e32c6267b7aaf79345bbc279fd34"
SUITES = {
    "staged-independent-24-v1.json": (
        "a5fd94b0b25134e8f294d5aaa9c31c969de320eb528e220f8a728ce33e1b9666",
        24,
    ),
    "blinded-diary-v1.json": (FROZEN, 36),
    "confirmation-diary-v1.json": (
        "f2620026c1b5461acd8e4799ef06982bf31e7399e1c0191af38429d27f88aeca",
        24,
    ),
    "confirmation-diary-120-v1.json": (
        "f9b4e71e9deaf99c4093349372cca3b2dc9cd8b32ecf91aeb02d9306127c147c",
        120,
    ),
}
MODES = ("legacy", "input", "compact", "contrast")


def elapsed(start):
    return round((time.perf_counter() - start) * 1000, 3)


class GoldNames:
    source = "gold_name_spans"

    def __init__(self, case):
        self.spans = [
            (m["type"], m["start"], m["end"])
            for m in case["mentions"]
            if m["source"] == "name"
        ]

    def detect(self, text):
        return explicit_mentions(text, self.spans)


class ObservedDetector:
    """Record the first-stage spans even when later alignment blocks the request."""

    def __init__(self, detector):
        self.detector = detector
        self.spans = None
        self.ms = 0

    def __getattr__(self, name):
        return getattr(self.detector, name)

    def detect(self, text):
        started = time.perf_counter()
        try:
            mentions = self.detector.detect(text)
        finally:
            self.ms = elapsed(started)
        self.spans = [[m.type, m.start, m.end] for m in mentions]
        return mentions


class TimedJudge:
    def __init__(self, judge):
        self.judge, self.identity = judge, judge.identity
        self.ms = 0
        self.calls = 0
        self.bundle_hash = None

    def decide(self, bundle):
        self.calls += 1
        self.bundle_hash = hashlib.sha256(
            json.dumps(bundle, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()
        started = time.perf_counter()
        try:
            return self.judge.decide(bundle)
        finally:
            self.ms += elapsed(started)


def location(m):
    return m["start"], m["end"], m["type"]


def score_assignments(gold, new_canonicals, predictions):
    answers = [predictions.get(location(m), "missing") for m in gold]
    correct_spans = set(predictions) == {location(m) for m in gold}
    identity_ok, wrong_existing = True, False
    for m, prediction in zip(gold, answers):
        target = m["target"]
        if target is None:
            identity_ok &= prediction is None
        elif target in new_canonicals:
            identity_ok &= isinstance(prediction, str) and prediction.startswith("new/")
        else:
            identity_ok &= prediction == "registered/" + target
        wrong_existing |= bool(
            prediction
            and prediction.startswith("registered/")
            and prediction != "registered/" + str(target)
        )
    pairs = [
        (a["target"] == b["target"], answers[i] == answers[j])
        for i, a in enumerate(gold)
        for j, b in enumerate(gold[:i])
        if a["target"] is not None
        and b["target"] is not None
        and answers[i] not in (None, "missing")
        and answers[j] not in (None, "missing")
    ]
    merged = any(not expected and actual for expected, actual in pairs)
    split = any(expected and not actual for expected, actual in pairs)
    return dict(
        exact=bool(correct_spans and identity_ok and not merged and not split),
        answers=answers,
        correct_spans=correct_spans,
        wrong_registered_id=wrong_existing,
        false_merge=merged,
        false_split=split,
    )


def benchmark_resolver(retriever, judge, collision_review, early_collision_review):
    if collision_review or early_collision_review:
        return CollisionReviewResolver(
            retriever, judge, early_collision_review=early_collision_review
        )
    return ContextResolver(retriever, judge)


def evaluate_case(
    case,
    store,
    detector,
    retriever,
    model,
    *,
    collision_review=False,
    early_collision_review=False,
):
    registered = {}
    registered_tokens = {}
    canonical = dict(case["new_canonicals"])
    for e in case["registry"]:
        identity = uuid.uuid5(uuid.NAMESPACE_URL, f"diary-v1/{case['id']}/{e['key']}")
        with patch("privmask.local.uuid.uuid4", return_value=identity):
            row = store.register(
                "eval", e["type"], e["canonical"], e["label"], e.get("aliases", [])
            )
        registered[row["entity_id"]] = e["key"]
        registered_tokens[row["token"]] = e["key"]
        canonical[e["key"]] = e["canonical"]
    judge = TimedJudge(model)
    detector = ObservedDetector(detector)
    engine = MaskingEngine(store, "eval")
    resolver = benchmark_resolver(
        retriever, judge, collision_review, early_collision_review
    )
    gold = case["mentions"]
    fully_resolvable = all(m["target"] is not None for m in gold)
    result = {
        "id": case["id"],
        "fully_resolvable": fully_resolvable,
        "sent": False,
        "exact": False,
        "early_collision_review": False,
    }
    start = time.perf_counter()
    try:
        prepared = engine.prepare(case["id"], case["text"], detector, resolver=resolver)
        if collision_review or early_collision_review:
            result["collision_review"] = prepared["resolution"].get(
                "collision_review", {"collisions": [], "dependent": []}
            )
            result["early_collision_review"] = prepared["resolution"].get(
                "early_collision_review", False
            )
        result["prepare_ms"] = elapsed(start)
        plans = prepared["mentions"]
        result.update(
            held=bool(prepared["pending"]),
            plans=[
                {
                    k: p.get(k)
                    for k in (
                        "start",
                        "end",
                        "type",
                        "surface",
                        "action",
                        "entity_id",
                        "basis",
                        "antecedent_id",
                        "mention_id",
                    )
                }
                for p in plans
            ],
        )
        if prepared["pending"]:
            result["pending_sha256"] = fingerprint(prepared["pending"])
            predictions = {}
            for plan in plans:
                action = plan["action"]
                if action == "select_existing":
                    answer = "registered/" + registered[plan["entity_id"]]
                elif action == "create_new":
                    group = (
                        local.normalize(plan["type"], plan["surface"])
                        if plan["type"] in ("PHONE", "EMAIL")
                        else plan.get("new_group") or plan["mention_id"]
                    )
                    answer = "new/" + group
                else:
                    answer = None
                predictions[location(plan)] = answer
            result.update(score_assignments(gold, case["new_canonicals"], predictions))
            result["held_ms"] = result["prepare_ms"]
            return result
        finalize_start = time.perf_counter()
        payload = engine.finalize(case["id"])
        result.update(
            sent=True,
            finalize_ms=elapsed(finalize_start),
            ready_ms=elapsed(start),
            masked_text=payload["masked_text"],
        )
        covered = {i for p in plans for i in range(p["start"], p["end"])}
        result["exposed_spans"] = [
            m["surface"]
            for m in gold
            if m["source"] != "reference"
            and any(i not in covered for i in range(m["start"], m["end"]))
        ]
        restore_start = time.perf_counter()
        result["roundtrip_ok"] = engine.roundtrip(case["id"]) == case["text"]
        tokens = [m.group() for m in TOKEN.finditer(payload["masked_text"])]
        if len(tokens) != len(plans):
            raise ValueError("finalized masking token count and plans disagree")
        predictions = {}
        for plan, token in zip(plans, tokens):
            predictions[location(plan)] = (
                "registered/" + registered_tokens[token]
                if token in registered_tokens
                else "new/" + token
            )
        result.update(score_assignments(gold, case["new_canonicals"], predictions))
        result["issued_tokens"] = tokens
        probe = " / ".join(tokens) if tokens else "확인했어."
        restored = engine.restore(
            case["id"],
            {
                "request_id": case["id"],
                "response_source": "model",
                "masked_response": probe,
                "retrieved_record_ids": [],
                "retrieved_entity_refs": [],
            },
        )["restored_text"]
        result["restore_ms"] = elapsed(restore_start)
        result["restored_probe"] = restored
        result["comparable_restore"] = bool(gold and fully_resolvable)
        if result["comparable_restore"]:
            result["gold_restore_ok"] = result[
                "correct_spans"
            ] and restored == " / ".join(canonical[m["target"]] for m in gold)
        return result
    except PrivacyError as error:
        result.update(error=error.code, exact=False)
        return result
    finally:
        result.update(
            total_ms=elapsed(start),
            judge_ms=round(judge.ms, 3),
            judge_calls=judge.calls,
            bundle_hash=judge.bundle_hash,
            detector_spans=detector.spans,
            detector_ms=detector.ms,
        )


def percentile(data, q):
    if not data:
        return None
    return (
        statistics.median(data)
        if q == 0.5
        else sorted(data)[math.ceil(len(data) * q) - 1]
    )


def summarize(rows):
    sent = [r for r in rows if r["sent"]]
    comparable = [r for r in sent if r.get("comparable_restore")]
    report = {
        "cases": len(rows),
        "exact": sum(r["exact"] for r in rows),
        "errors": sum("error" in r for r in rows),
        "auto": len(sent),
        "wrong_auto": sum(not r["exact"] for r in sent),
        "unnecessary_holds": sum(
            r.get("held", False) and r["fully_resolvable"] for r in rows
        ),
        "unsafe_ambiguous_auto": sum(not r["fully_resolvable"] for r in sent),
        "wrong_existing_auto": sum(r.get("wrong_registered_id", False) for r in sent),
        "false_merge_auto": sum(r.get("false_merge", False) for r in sent),
        "false_split_auto": sum(r.get("false_split", False) for r in sent),
        "raw_leak_cases": sum(bool(r.get("exposed_spans")) for r in sent),
        "raw_leaked_mentions": sum(len(r.get("exposed_spans", [])) for r in sent),
        "roundtrip_ok": sum(r.get("roundtrip_ok", False) for r in sent),
        "gold_restore_compared": len(comparable),
        "gold_restore_ok": sum(r.get("gold_restore_ok", False) for r in comparable),
        "judge_calls": sum(r["judge_calls"] for r in rows),
    }
    for key in ("ready_ms", "held_ms", "judge_ms", "restore_ms", "total_ms"):
        values = [
            r[key] for r in rows if key in r and (key != "judge_ms" or r["judge_calls"])
        ]
        report[key] = {
            q: percentile(values, v) for q, v in (("p50", 0.5), ("p95", 0.95))
        }
    return report


def choose(summary):
    eligible = [
        m
        for m in MODES
        if summary[m]["errors"] == 0
        and summary[m]["auto"] >= math.ceil(0.75 * summary["legacy"]["auto"])
    ]
    return min(
        eligible,
        key=lambda m: (
            summary[m]["wrong_auto"],
            -summary[m]["exact"],
            summary[m]["unnecessary_holds"],
            summary[m]["ready_ms"]["p50"]
            if summary[m]["ready_ms"]["p50"] is not None
            else math.inf,
            MODES.index(m),
        ),
        default=None,
    )


def pareto(summary):
    points = {
        m: (
            s["errors"],
            s["wrong_auto"],
            -s["exact"],
            s["unnecessary_holds"],
            -s["auto"],
            s["ready_ms"]["p50"] if s["ready_ms"]["p50"] is not None else math.inf,
        )
        for m, s in summary.items()
    }
    return [
        m
        for m, left in points.items()
        if not any(
            all(b <= a for a, b in zip(left, right))
            and any(b < a for a, b in zip(left, right))
            for other, right in points.items()
            if other != m
        )
    ]


def evaluate_lane(
    cases,
    modes,
    detector,
    retriever,
    judges,
    out,
    lane,
    *,
    collision_review=False,
    early_collision_review=False,
):
    rows = {m: [] for m in modes}
    for i, case in enumerate(cases):
        order = modes[i % len(modes) :] + modes[: i % len(modes)]
        for mode in order:
            with tempfile.TemporaryDirectory() as directory:
                store = LocalStore(str(Path(directory) / "case.sqlite3"))
                try:
                    rows[mode].append(
                        evaluate_case(
                            case,
                            store,
                            detector or GoldNames(case),
                            retriever,
                            judges[mode],
                            collision_review=collision_review,
                            early_collision_review=early_collision_review,
                        )
                    )
                finally:
                    store.close()
        if len({rows[m][-1]["bundle_hash"] for m in modes}) != 1:
            raise ValueError(f"unpaired candidates: {lane}/{case['id']}")
        output(rows, out / f"cases-{lane}.json")
        if (i + 1) % 6 == 0:
            print(f"{lane} {i + 1}/{len(cases)}", flush=True)
    return {m: summarize(rs) for m, rs in rows.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_cuda_runtime_args(parser)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument(
        "--gguf", type=Path, default=Path("/models/Qwen3-1.7B-Q4_K_M.gguf")
    )
    parser.add_argument(
        "--e5-dir", type=Path, default=Path("/models/multilingual-e5-small-portable")
    )
    parser.add_argument("--ner-dir", type=Path, default=Path("/ner"))
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path("/evaluation/pipeline-selection/blinded-diary-v1.json"),
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8081)
    parser.add_argument("--expected-sha256", default=REFERENCE_Q4_SHA)
    parser.add_argument(
        "--judge-family", choices=("qwen", "kanana", "exaone", "gemma4"), default="qwen"
    )
    parser.add_argument("--gemma-tokenizer", type=Path)
    parser.add_argument("--formats", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--all-ner", action="store_true")
    parser.add_argument(
        "--collision-review",
        action="store_true",
        help="Hold confirmed same-name collisions and their explicit dependent mentions before finalization.",
    )
    parser.add_argument(
        "--early-collision-review",
        action="store_true",
        help="Enable collision review and skip the judge for a single automatically detected confirmed name collision.",
    )
    lane = parser.add_mutually_exclusive_group()
    lane.add_argument("--gold-only", action="store_true")
    lane.add_argument("--ner-only", action="store_true")
    parser.add_argument(
        "--frontend",
        choices=(
            "current",
            "production-combined",
            "combined-int8",
            "combined-fp32",
            "combined-union",
            "combined-klue-fp32",
        ),
        default="current",
    )
    parser.add_argument(
        "--development-cases",
        type=Path,
        help="Use the previous linking evaluation schema and mark its results as development.",
    )
    args = parser.parse_args()
    modes = tuple(args.formats)
    if len(set(modes)) != len(modes):
        parser.error("formats must be unique")
    if args.judge_family in ("kanana", "exaone", "gemma4") and modes != ("input",):
        parser.error(
            "the matched alternative-model benchmark uses the input-compressed format"
        )
    raw = args.cases.read_bytes().replace(b"\r\n", b"\n")
    suite_hash, suite_size = SUITES.get(args.cases.name, (None, None))
    if hashlib.sha256(raw).hexdigest() != suite_hash:
        raise ValueError("suite hash changed")
    with args.gguf.open("rb") as weights:
        digest = hashlib.file_digest(weights, "sha256").hexdigest()
        if digest != args.expected_sha256.lower():
            raise ValueError("unexpected GGUF")
    cases = json.loads(raw)
    if len(cases) != suite_size or len({c["id"] for c in cases}) != suite_size:
        raise ValueError("invalid suite case IDs")
    args.out.mkdir(parents=True, exist_ok=True)
    url = f"http://127.0.0.1:{args.port}"
    alias = args.gguf.stem
    command = cuda_command(args, alias=alias)
    judge_class = LocalLinkJudge
    if args.judge_family == "kanana":
        from benchmark.kanana_link_judge import (
            KananaLinkJudge,
            server_template_args,
            verify_server_template,
        )

        judge_class = KananaLinkJudge
        command.extend(server_template_args())
    elif args.judge_family == "exaone":
        from benchmark.exaone_link_judge import (
            ExaoneLinkJudge,
            server_template_args,
            verify_server_template,
        )

        judge_class = ExaoneLinkJudge
        command.extend(server_template_args(args.gguf, args.out))
    elif args.judge_family == "gemma4":
        from benchmark.gemma_mobile_link_judge import GemmaMobileLinkJudge

        if not args.gemma_tokenizer:
            parser.error(
                "Gemma requires the pinned official --gemma-tokenizer directory"
            )
        judge_class = partial(GemmaMobileLinkJudge, token_dir=args.gemma_tokenizer)
    timers = {}
    start = time.perf_counter()
    embedder = E5Embedder(args.e5_dir, model_file="model.onnx")
    timers["e5_ms"] = elapsed(start)
    retriever = CandidateRetriever(embedder, 5)
    judges = {
        m: (
            ContrastJudge(url + "/v1", alias, model_revision=digest)
            if m == "contrast"
            else judge_class(url + "/v1", alias, model_revision=digest, wire_format=m)
        )
        for m in modes
    }
    report = {
        "corpus": args.cases.stem,
        "corpus_sha256": suite_hash,
        "weights_sha256": digest,
        "model": alias,
        "judge_family": args.judge_family,
        "command": command,
        "runtime_settings": cuda_runtime_settings(args),
        "collision_review": args.collision_review or args.early_collision_review,
        "early_collision_review": args.early_collision_review,
        "collision_policy_sha256": policy_digest()
        if args.collision_review or args.early_collision_review
        else None,
        "duty_percent": 100,
        "initialization": timers,
        "case_order": "rotated modes, fresh SQLite per case/mode",
        "encoder": embedder.identity,
        "judges": {m: j.identity for m, j in judges.items()},
    }
    log = args.out / "server.log"
    with log.open("w", encoding="utf-8") as stream:
        start = time.perf_counter()
        proc = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT)
        try:
            wait_for_server(proc, url)
            timers["judge_server_ms"] = elapsed(start)
            if args.judge_family == "qwen":
                timers["qwen_ms"] = timers["judge_server_ms"]
            elif args.judge_family == "gemma4":
                report["native_template_check"] = judges["input"].probe()
            else:
                report["native_template_check"] = verify_server_template(url)
            report["offload"] = cuda_offload_evidence(
                log.read_text(encoding="utf-8", errors="replace")
            )
            # Warm each requested format on an independent synthetic example.
            warm_text = "작곡 선생님 오휘선에게 인사했다."
            warm = {
                "id": "warm",
                "text": warm_text,
                "registry": [
                    {
                        "key": "teacher",
                        "type": "PERSON",
                        "canonical": "오휘선",
                        "label": "작곡 선생님",
                    }
                ],
                "mentions": [
                    {
                        "surface": "오휘선",
                        "start": warm_text.index("오휘선"),
                        "end": warm_text.index("오휘선") + 3,
                        "type": "PERSON",
                        "source": "name",
                        "target": "teacher",
                    }
                ],
                "new_canonicals": {},
            }
            for m in modes:
                db = LocalStore(":memory:")
                try:
                    row = evaluate_case(
                        warm,
                        db,
                        GoldNames(warm),
                        retriever,
                        judges[m],
                        collision_review=args.collision_review,
                        early_collision_review=args.early_collision_review,
                    )
                    if "error" in row or row["judge_calls"] != 1:
                        raise ValueError(f"warmup failed for {m}: {row.get('error')}")
                finally:
                    db.close()
            if args.development_cases:
                development = json.loads(args.development_cases.read_bytes())
                report.update(
                    corpus_sha256=hashlib.sha256(
                        args.development_cases.read_bytes()
                    ).hexdigest(),
                    evaluation="previously observed development examples",
                )
                report["development"] = {}
                for m in modes:
                    result = evaluate(
                        development,
                        benchmark_resolver(
                            retriever,
                            judges[m],
                            args.collision_review,
                            args.early_collision_review,
                        ),
                    )
                    output(result, args.out / f"development-{m}.json")
                    report["development"][m] = {
                        "correct": result["correct"],
                        **result["metrics"],
                        "errors": result["errors"],
                    }
                output(report, args.out / "summary.json")
                return
            finalists = modes
            if not args.ner_only:
                report["gold"] = evaluate_lane(
                    cases,
                    modes,
                    None,
                    retriever,
                    judges,
                    args.out,
                    "gold",
                    collision_review=args.collision_review,
                    early_collision_review=args.early_collision_review,
                )
                report["winner"] = (
                    choose(report["gold"]) if set(modes) == set(MODES) else None
                )
                report["gold_pareto"] = pareto(report["gold"])
                output(report, args.out / "summary.json")
                if args.gold_only:
                    return
                finalists = tuple(
                    m
                    for m in modes
                    if args.all_ner or m in ("legacy", report["winner"])
                )
            if not finalists:
                parser.error(
                    "a format subset without legacy requires --gold-only or --all-ner"
                )
            start = time.perf_counter()
            if args.frontend == "current":
                frontend = nullcontext(NERDetector(args.ner_dir, quantized=True))
            elif args.frontend == "production-combined":
                from privmask.detectors import build_detector

                frontend = nullcontext(
                    build_detector("combined", ner_directory=args.ner_dir)
                )
            else:
                from benchmark.combined_frontend import combined_frontend

                frontend = combined_frontend(
                    args.ner_dir, precision=args.frontend.removeprefix("combined-")
                )
            with frontend as ner:
                timers["ner_ms"] = elapsed(start)
                report["frontend"] = args.frontend
                report["ner_identity"] = ner.identity
                report["ner"] = evaluate_lane(
                    cases,
                    finalists,
                    ner,
                    retriever,
                    judges,
                    args.out,
                    "ner",
                    collision_review=args.collision_review,
                    early_collision_review=args.early_collision_review,
                )
            report["ner_pareto"] = pareto(report["ner"])
            if args.judge_family == "gemma4":
                output(
                    judges["input"].trace,
                    args.out / "gemma-model-timings-including-warmup.json",
                )
            output(report, args.out / "summary.json")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    main()
