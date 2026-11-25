"""Capture or replay the frozen synthetic identity cases without contacting a model.

Run from ai/ using python -m benchmark.confirmation_sampler_parity --help.
Pass the generated requests.json to identity_prefix_grammar.cpp with
confirmation-pairs in place of the repetition count, then replay its JSONL here.
"""

import argparse
import hashlib
import json
from contextlib import nullcontext
from math import ceil
from pathlib import Path
from statistics import median
from unittest.mock import patch

from privacy_memory.semantic import E5Embedder
from privmask.linking import LocalLinkJudge
from privmask.local import LocalStore
from privmask.ner import NERDetector
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever
from scripts.evaluate_diary_pipelines import MODES, SUITES, GoldNames, evaluate_case
from scripts.judge_contrast_experiment import ContrastJudge


def save(path, obj):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def encoded_request(case, fmt, body):
    messages = body["messages"]
    if [m["role"] for m in messages] != ["system", "user"]:
        raise ValueError("unsupported chat roles")
    if body["temperature"] != 0 or body["chat_template_kwargs"] != {
        "enable_thinking": False
    }:
        raise ValueError("unsupported sampling or thinking mode")
    return {
        "case": case["id"],
        "format": fmt,
        "system": messages[0]["content"],
        "prompt": messages[1]["content"],
        "grammar": body["grammar"],
        "max_tokens": body["max_tokens"],
    }


def run_case(case, fmt, ner, retriever, judge, collision_review, reply=None):
    requests = []

    def intercept(url, body, *args, **kwargs):
        if not kwargs.get("local_only"):
            raise ValueError("identity request did not require loopback")
        requests.append(encoded_request(case, fmt, body))
        if len(requests) > 1:
            raise ValueError("multiple Qwen calls require a sequential parity design")
        if reply is None:
            raise PrivacyError("parity_capture_complete")
        if "response" not in reply:
            raise PrivacyError("parity_model_inference_failed")
        return {
            "choices": [
                {"finish_reason": "stop", "message": {"content": reply["response"]}}
            ]
        }

    store = LocalStore(":memory:")
    try:
        with patch("privmask.transport.post_json", side_effect=intercept):
            result = evaluate_case(
                case,
                store,
                ner or GoldNames(case),
                retriever,
                judge,
                collision_review=collision_review,
            )
    finally:
        store.close()
    if result["judge_calls"] != len(requests) and "error" not in result:
        raise ValueError("judge call bypassed the capture boundary")
    return requests, result


def policy_outcomes(row):
    # Keep identity, eligibility and committed-token results; timings vary on replay.
    keys = (
        "error",
        "exact",
        "held",
        "sent",
        "correct_spans",
        "wrong_registered_id",
        "false_merge",
        "false_split",
        "answers",
        "issued_tokens",
        "exposed_spans",
        "masked_text",
        "roundtrip_ok",
        "comparable_restore",
        "gold_restore_ok",
        "restored_probe",
    )
    return {k: row[k] for k in keys if k in row}


def distribution(values):
    ordered = sorted(values)
    return {
        "p50": round(median(ordered), 3),
        "p95_nearest_rank": round(ordered[ceil(len(ordered) * 0.95) - 1], 3),
    }


def paired_times(pairs):
    emitted = [pair for pair in pairs if pair["both_emitted"]]
    metrics = ("total_ms", "first_token_ms", "prefill_ms", "decode_ms", "sample_ms")
    result = {}
    for metric in metrics:
        standard = [pair["standard"][metric] for pair in emitted]
        fast = [pair["fast"][metric] for pair in emitted]
        if not standard:
            continue
        result[metric] = {
            "standard": distribution(standard),
            "fast": distribution(fast),
            "median_paired_saving_ms": round(
                median(s - f for s, f in zip(standard, fast)), 3
            ),
            "fast_faster_in": sum(f < s for s, f in zip(standard, fast)),
        }
    return result


def execute(args, cases, ner, retriever, judge):
    raw = []
    details = []
    if args.replay:
        stored = json.loads((args.out / "requests.json").read_text(encoding="utf-8"))
        native = [
            json.loads(line)
            for line in args.replay.read_text(encoding="utf-8").splitlines()
        ]
        finished = [r for r in native if r["event"] == "confirmation_pair"]
        pairs = {r["case"]: r for r in finished}
        if (
            len(finished) != len(pairs)
            or len(pairs) != len(stored)
            or set(pairs) != {r["case"] for r in stored}
        ):
            raise ValueError("incomplete or duplicate paired requests")
    for case in cases:
        captured, initial = run_case(
            case, args.format, ner, retriever, judge, args.collision_review
        )
        detail = {
            "case": case["id"],
            "bundle_hash": initial["bundle_hash"],
            "judge_calls": initial["judge_calls"],
        }
        if captured:
            if initial.get("error") != "parity_capture_complete":
                raise ValueError("capture not isolated")
            raw.extend(captured)
            if args.replay:
                pair = pairs[case["id"]]
                outcomes = {}
                for label in ("standard", "fast"):
                    replayed, outcome = run_case(
                        case,
                        args.format,
                        ner,
                        retriever,
                        judge,
                        args.collision_review,
                        pair[label],
                    )
                    if (
                        captured != replayed
                        or initial["bundle_hash"] != outcome["bundle_hash"]
                    ):
                        raise ValueError("candidate set or wire changed during replay")
                    outcomes[label] = policy_outcomes(outcome)
                detail.update(
                    both_emitted=pair["both_emitted"],
                    same_tokens=pair["same_tokens"],
                    same_json=pair["same_json"],
                    policy_equal=outcomes["standard"] == outcomes["fast"],
                    outcomes=outcomes,
                )
        else:
            detail["no_wire_request"] = policy_outcomes(initial)
        details.append(detail)
    report = {
        "suite": args.cases.name,
        "suite_sha256": SUITES[args.cases.name][0],
        "format": args.format,
        "frontend": args.frontend,
        "collision_review": args.collision_review,
        "cases": len(cases),
        "judge_requests": len(raw),
        "rows": details,
    }
    if args.replay:
        if raw != stored:
            raise ValueError("frozen captured requests changed before replay")
        measured = [r for r in details if "both_emitted" in r]
        emitted = [r for r in measured if r["both_emitted"]]
        report["comparison"] = {
            "paired_requests": len(measured),
            "both_emitted_json": len(emitted),
            "same_tokens": sum(r["same_tokens"] for r in emitted),
            "same_json": sum(r["same_json"] for r in emitted),
            "same_policy": sum(r["policy_equal"] for r in emitted),
            "same_policy_on_incorrect_standard": sum(
                not r["outcomes"]["standard"]["exact"] and r["policy_equal"]
                for r in emitted
            ),
            "incorrect_standard": sum(
                not r["outcomes"]["standard"]["exact"] for r in emitted
            ),
            "held_standard": sum(
                bool(r["outcomes"]["standard"].get("held")) for r in emitted
            ),
        }
        report["paired_timings"] = paired_times(finished)
        report["paired_timings_excluding_first_case"] = paired_times(finished[1:])
        report["native_run"] = {
            "explicit_warmup": False,
            "model_load_in_timed_request": False,
            "repetitions_per_case_per_sampler": 1,
            "fast_first": sum(pair["fast_first"] for pair in finished),
            "standard_first": sum(not pair["fast_first"] for pair in finished),
            "first_case": finished[0]["case"],
            "first_case_total_ms": {
                side: finished[0][side].get("total_ms") for side in ("standard", "fast")
            },
            "failures": [
                {
                    "case": pair["case"],
                    "standard": pair["standard"].get("error"),
                    "fast": pair["fast"].get("error"),
                }
                for pair in finished
                if not pair["both_emitted"]
            ],
        }
        if args.reference_lane:
            official = json.loads(args.reference_lane.read_text(encoding="utf-8"))[
                args.format
            ]
            by_id = {r["id"]: r for r in official}
            if len(by_id) != len(official) or set(by_id) != {
                r["case"] for r in details
            }:
                raise ValueError("reference lane does not cover the same suite")
            for row in details:
                ref = by_id[row["case"]]
                row["reference_bundle_equal"] = row["bundle_hash"] == ref["bundle_hash"]
                actual = (
                    row["outcomes"]["standard"]
                    if "outcomes" in row
                    else row["no_wire_request"]
                )
                row["reference_policy_equal"] = actual == policy_outcomes(ref)
            report["reference"] = {
                "cases": len(details),
                "same_bundle": sum(r["reference_bundle_equal"] for r in details),
                "same_standard_policy": sum(
                    r["reference_policy_equal"] for r in details
                ),
                "reference_file_sha256": hashlib.sha256(
                    args.reference_lane.read_bytes()
                ).hexdigest(),
            }
        save(args.out / "policy-parity.json", report)
    else:
        save(args.out / "requests.json", raw)
        save(args.out / "capture.json", report)
    print(f"{len(cases)} cases, {len(raw)} native request pairs")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--cases",
        type=Path,
        default=Path("evaluation/pipeline-selection/confirmation-diary-v1.json"),
    )
    p.add_argument("--e5-dir", type=Path, required=True)
    p.add_argument("--format", choices=MODES, required=True)
    p.add_argument(
        "--frontend",
        choices=("gold", "current", "combined-int8", "combined-fp32", "combined-union"),
        required=True,
    )
    p.add_argument("--ner-dir", type=Path)
    p.add_argument("--collision-review", action="store_true")
    p.add_argument(
        "--single-cpu-thread",
        action="store_true",
        help="Use one ONNX worker for background capture/replay on a busy host.",
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--replay", type=Path)
    p.add_argument(
        "--reference-lane",
        type=Path,
        help="On replay, compare with the selected HTTP evaluator's cases-ner.json.",
    )
    args = p.parse_args()
    if args.reference_lane and not args.replay:
        p.error("reference lane comparison requires native replies")
    raw = args.cases.read_bytes().replace(b"\r\n", b"\n")
    digest, count = SUITES.get(args.cases.name, (None, None))
    if (
        digest is None
        or args.cases.name == "blinded-diary-v1.json"
        or hashlib.sha256(raw).hexdigest() != digest
    ):
        p.error("requires a frozen independent confirmation fixture")
    cases = json.loads(raw)
    if len(cases) != count or len({c["id"] for c in cases}) != count:
        p.error("incomplete confirmation")
    if args.frontend != "gold" and not args.ner_dir:
        p.error("provide NER model for detected spans")
    args.out.mkdir(exist_ok=True, parents=True)
    if args.single_cpu_thread:
        import onnxruntime as ort

        create_session = ort.InferenceSession

        def single_threaded(path, sess_options=None, **kwargs):
            options = sess_options or ort.SessionOptions()
            options.intra_op_num_threads = 1
            options.inter_op_num_threads = 1
            return create_session(path, sess_options=options, **kwargs)

        ort.InferenceSession = single_threaded
    retriever = CandidateRetriever(E5Embedder(args.e5_dir, model_file="model.onnx"), 5)
    judge = (
        ContrastJudge()
        if args.format == "contrast"
        else LocalLinkJudge(wire_format=args.format)
    )
    if args.frontend == "gold":
        front = nullcontext(None)
    elif args.frontend == "current":
        front = nullcontext(NERDetector(args.ner_dir, quantized=True))
    else:
        from benchmark.combined_frontend import combined_frontend

        front = combined_frontend(
            args.ner_dir, precision=args.frontend.removeprefix("combined-")
        )
    with front as ner:
        execute(args, cases, ner, retriever, judge)


if __name__ == "__main__":
    main()
