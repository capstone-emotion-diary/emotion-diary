"""Interleave three real preparation paths on one resident CUDA Qwen worker.

Run from ai/. The worker speaks JSON lines on stdin/stdout. Each timed row
uses production detection, E5, its own on-disk registry, and real finalization.
The intercepted transport changes only how LocalLinkJudge reaches llama.cpp.
"""

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from statistics import median
from unittest.mock import patch

from benchmark.confirmation_sampler_parity import encoded_request, policy_outcomes
from privacy_memory.semantic import E5Embedder
from privmask.detectors import build_detector
from privmask.linking import LocalLinkJudge
from privmask.local import LocalStore
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever
from scripts.compare_detector_judges import time_to_disposition
from scripts.evaluate_diary_pipelines import SUITES, evaluate_case, percentile
from scripts.score_diary_records import rescore

ARMS = ("baseline", "early", "forced")
FIXTURES = Path(__file__).resolve().parents[1] / "evaluation/pipeline-selection"
SUITE = FIXTURES / "confirmation-diary-120-v1.json"
MODEL_SHA = "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5"


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def measure(case, arm, worker, detector, retriever, judge, cache):
    native = {}

    def infer(url, body, api_key=None, **options):
        if api_key is not None or not options.get("local_only") or native:
            raise ValueError("expected a single local judge call")
        request = encoded_request(case, "input", body)
        request.update(forced=arm == "forced", cache=cache)
        worker.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
        worker.stdin.flush()
        line = worker.stdout.readline()
        if not line:
            raise RuntimeError(f"native worker exited unexpectedly: {worker.poll()}")
        reply = json.loads(line)
        if "error" in reply:
            native["error"] = reply["error"]
            raise PrivacyError("native_inference_failed", stage="identity")
        if reply["case"] != case["id"] or reply["forced"] != request["forced"]:
            raise ValueError("native reply does not match requested arm")
        native.update(
            {
                k: v
                for k, v in reply.items()
                if k not in ("response", "output_tokens_with_eog")
            }
        )
        native["tokens_sha256"] = digest(reply["output_tokens_with_eog"])
        native["json_sha256"] = digest(json.loads(reply["response"]))
        return {
            "choices": [
                {"finish_reason": "stop", "message": {"content": reply["response"]}}
            ]
        }

    with tempfile.TemporaryDirectory() as tmp:
        store = LocalStore(str(Path(tmp) / "case.sqlite3"))
        try:
            with patch("privmask.transport.post_json", new=infer):
                row = evaluate_case(
                    case,
                    store,
                    detector,
                    retriever,
                    judge,
                    collision_review=True,
                    early_collision_review=arm == "early",
                )
        finally:
            store.close()
    checked = rescore(case, row)
    if policy_outcomes(checked) != policy_outcomes(row):
        raise ValueError(f"issued-token audit differs: {case['id']}/{arm}")
    return dict(arm=arm, native=native, **row)


def timing(pairs):
    if not pairs:
        return {"n": 0}
    base, candidate = zip(*pairs)
    savings = [x - y for x, y in pairs]
    return {
        "n": len(pairs),
        "baseline_p50_ms": percentile(base, 0.5),
        "candidate_p50_ms": percentile(candidate, 0.5),
        "baseline_p95_ms": percentile(base, 0.95),
        "candidate_p95_ms": percentile(candidate, 0.95),
        "median_paired_saving_ms": round(median(savings), 3),
        "candidate_faster_cases": sum(value > 0 for value in savings),
    }


def compare(rows, arm):
    ready, called_ready, held, skipped, phases = [], [], [], [], []
    differences = {
        k: []
        for k in (
            "policy",
            "detector",
            "pending_review",
            "bundle_on_shared_calls",
            "tokens_on_shared_calls",
            "json_on_shared_calls",
        )
    }
    for case_id, arms in rows.items():
        a, b = arms["baseline"], arms[arm]
        phases.append((time_to_disposition(a), time_to_disposition(b)))
        if a["sent"] and b["sent"]:
            ready.append((a["ready_ms"], b["ready_ms"]))
            if a["judge_calls"] and b["judge_calls"]:
                called_ready.append(ready[-1])
        if a.get("held") and b.get("held"):
            held.append((a["held_ms"], b["held_ms"]))
            if a["pending_sha256"] != b["pending_sha256"]:
                differences["pending_review"].append(case_id)
        if b.get("early_collision_review") and a.get("held") and b.get("held"):
            skipped.append((a["held_ms"], b["held_ms"]))
        if policy_outcomes(a) != policy_outcomes(b):
            differences["policy"].append(case_id)
        if a["detector_spans"] != b["detector_spans"]:
            differences["detector"].append(case_id)
        if a["judge_calls"] and b["judge_calls"]:
            for key, same in (
                ("bundle", a["bundle_hash"] == b["bundle_hash"]),
                (
                    "tokens",
                    a["native"].get("tokens_sha256")
                    == b["native"].get("tokens_sha256"),
                ),
                (
                    "json",
                    a["native"].get("json_sha256") == b["native"].get("json_sha256"),
                ),
            ):
                if not same:
                    differences[key + "_on_shared_calls"].append(case_id)
    return {
        "jointly_sent": timing(ready),
        "jointly_sent_with_qwen": timing(called_ready),
        "jointly_held": timing(held),
        "early_held_subset": timing(skipped),
        "all_dispositions": timing(phases),
        "different_case_ids": differences,
    }


def quality(rows):
    sent = [r for r in rows if r["sent"]]
    return {
        "cases": len(rows),
        "sent": len(sent),
        "correct_sent": sum(r["exact"] for r in sent),
        "exact": sum(r["exact"] for r in rows),
        "judge_calls": sum(r["judge_calls"] for r in rows),
        "held": sum(bool(r.get("held")) for r in rows),
        "unneeded_holds": sum(
            bool(r.get("held") and r["fully_resolvable"]) for r in rows
        ),
        "error_ids": {r["id"]: r["error"] for r in rows if "error" in r},
        "exposed_documents": {
            r["id"]: r["exposed_spans"] for r in sent if r["exposed_spans"]
        },
        "wrong_existing_ids": [r["id"] for r in sent if r["wrong_registered_id"]],
        "false_merges": [r["id"] for r in sent if r["false_merge"]],
        "false_splits": [r["id"] for r in sent if r["false_split"]],
        "roundtrip_ok": sum(r["roundtrip_ok"] for r in sent),
        "early_skip_ids": [r["id"] for r in rows if r.get("early_collision_review")],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("worker", "backend-dir", "gguf", "ner-dir", "e5-dir", "out"):
        parser.add_argument("--" + flag, required=True, type=Path)
    parser.add_argument(
        "--cache",
        action="store_true",
        help="prewarm only allowlisted public instructions",
    )
    args = parser.parse_args()
    source = SUITE.read_bytes().replace(b"\r\n", b"\n")
    cases = json.loads(source)
    suite_hash = hashlib.sha256(source).hexdigest()
    if (
        SUITES[SUITE.name] != (suite_hash, len(cases))
        or len({c["id"] for c in cases}) != 120
    ):
        raise ValueError("expected the frozen 120-case suite")
    with args.gguf.open("rb") as fp:
        if hashlib.file_digest(fp, "sha256").hexdigest() != MODEL_SHA:
            raise ValueError("expected pinned Qwen3-4B Q4_K_M")
    args.out.mkdir(parents=True, exist_ok=True)
    detector = build_detector("combined", ner_directory=args.ner_dir)
    retriever = CandidateRetriever(E5Embedder(args.e5_dir, model_file="model.onnx"), 5)
    judge = LocalLinkJudge(wire_format="input")
    rows = {}
    command = [
        str(args.worker),
        str(args.backend_dir),
        str(args.gguf),
        "-",
        "-",
        "--stdio",
    ]
    with (
        (args.out / "engine.log").open("w") as log,
        (args.out / "rows.jsonl").open("x", encoding="utf-8") as raw,
    ):
        with subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            text=True,
            encoding="utf-8",
        ) as worker:
            try:
                env = json.loads(worker.stdout.readline())
                if "4070 SUPER" not in env["device"] or env["gpu_model_bytes"] <= 0:
                    raise ValueError(f"unexpected GPU: {env}")
                warm = json.loads(
                    (FIXTURES / "native-timing-requests.json").read_bytes()
                )
                sample = next(
                    r for r in warm if r["case"] == "one" and r["format"] == "input"
                )
                for forced in (False, True):
                    worker.stdin.write(
                        json.dumps(dict(sample, forced=forced, cache=args.cache)) + "\n"
                    )
                    worker.stdin.flush()
                    warm_reply = json.loads(worker.stdout.readline())
                    if not warm_reply.get("correct") or (
                        args.cache and not warm_reply.get("public_tokens")
                    ):
                        raise ValueError(f"warmup failed: {warm_reply}")
                for i, case in enumerate(cases):
                    lanes = {}
                    for arm in ARMS[i % 3 :] + ARMS[: i % 3]:
                        row = measure(
                            case, arm, worker, detector, retriever, judge, args.cache
                        )
                        lanes[arm] = row
                        raw.write(json.dumps(row, ensure_ascii=False) + "\n")
                        raw.flush()
                    rows[case["id"]] = lanes
                    if (i + 1) % 6 == 0:
                        print(f"{i + 1}/{len(cases)} triplets", flush=True)
            finally:
                worker.stdin.close()
                if worker.wait(timeout=30):
                    raise RuntimeError("native worker did not exit cleanly")
    report = {
        "suite_sha256": suite_hash,
        "model_sha256": MODEL_SHA,
        "environment": env,
        "public_cache": args.cache,
        "detector": detector.identity,
        "design": "rotating three arms, one observation per arm/case, fresh file-backed SQLite, production combined frontend; no network",
        "quality": {a: quality([v[a] for v in rows.values()]) for a in ARMS},
        "comparisons": {a: compare(rows, a) for a in ("early", "forced")},
    }
    (args.out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
