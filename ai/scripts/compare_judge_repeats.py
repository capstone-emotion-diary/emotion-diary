"""Summarize two opposite-order measurements after re-auditing all four 120-case model arms."""

import argparse
import hashlib
import json
import statistics
from pathlib import Path

from scripts.compare_confirmation_runs import times
from scripts.compare_detector_judges import (
    compare,
    error_before_call,
    read_arm,
    time_to_disposition,
)
from scripts.evaluate_diary_pipelines import SUITES


def sample_pair(qwen, kanana):
    return {
        "qwen_ms": times(qwen),
        "kanana_ms": times(kanana),
        "paired_delta_kanana_minus_qwen_ms": times(
            [k - q for q, k in zip(qwen, kanana, strict=True)]
        ),
        "kanana_p50_minus_qwen_p50_ms": round(
            statistics.median(kanana) - statistics.median(qwen), 3
        )
        if qwen
        else None,
    }


def repeat_latencies(draws, eligible, measured):
    # Each tuple consists of Qwen1, Kanana1, Qwen2, Kanana2 for the same diary.
    paired = [r for r in draws if all(eligible(x) for x in r)]
    cohorts = [[measured(r[i]) for r in paired] for i in range(4)]
    q1, k1, q2, k2 = cohorts
    q_avg = [statistics.median(p) for p in zip(q1, q2, strict=True)]
    k_avg = [statistics.median(p) for p in zip(k1, k2, strict=True)]
    return {
        "same_diaries": [r[0]["id"] for r in paired],
        "qwen_then_kanana": sample_pair(q1, k1),
        "kanana_then_qwen": sample_pair(q2, k2),
        "per_diary_median_of_two_timings_per_model": sample_pair(q_avg, k_avg),
    }


def invariance(first, second):
    a, ma = first
    b, mb = second
    for key in (
        "model",
        "weights_sha256",
        "judge_family",
        "native_template_check",
        "frontend",
        "ner_identity",
        "encoder",
        "collision_review",
        "collision_policy_sha256",
        "duty_percent",
        "runtime_settings",
        "judges",
        "command",
    ):
        # The first Qwen recording predates this optional metadata field.
        # We still require identical model and judge hashes, server command,
        # tokenizer verification, and every actual input on the rerun.
        if key == "judge_family" and (
            ma["metadata"][key] is None or mb["metadata"][key] is None
        ):
            continue
        if ma["metadata"][key] != mb["metadata"][key]:
            raise ValueError(
                f"same-model rerun differs in {key} ({ma['run']}, {mb['run']})"
            )
    result = {}
    for field in (
        "detector_spans",
        "judge_calls",
        "bundle_hash",
        "error",
        "held",
        "sent",
        "exact",
        "wrong_registered_id",
        "false_merge",
        "false_split",
        "issued_tokens",
        "masked_text",
        "exposed_spans",
        "roundtrip_ok",
        "restored_probe",
        "comparable_restore",
        "gold_restore_ok",
    ):
        result[field] = [
            cid for cid, r in a.items() if r.get(field) != b[cid].get(field)
        ]
    result["prejudge_error"] = [
        cid for cid, r in a.items() if error_before_call(r) != error_before_call(b[cid])
    ]
    for field in ("detector_spans", "judge_calls", "bundle_hash", "prejudge_error"):
        if result[field]:
            raise ValueError(
                f"same-model rerun upstream differs in {field}: {result[field]}"
            )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--suite",
        type=Path,
        default=Path("evaluation/pipeline-selection/confirmation-diary-120-v1.json"),
    )
    for name in ("first-qwen", "first-kanana", "repeat-qwen", "repeat-kanana"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    raw = args.suite.read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(raw).hexdigest()
    cases = {c["id"]: c for c in json.loads(raw)}
    if SUITES[args.suite.name] != (digest, len(cases)) or len(cases) != 120:
        raise ValueError("expected frozen 120 diaries")
    folders = (args.first_qwen, args.first_kanana, args.repeat_qwen, args.repeat_kanana)
    arms = [read_arm(p, cases, digest) for p in folders]
    q1, k1, q2, k2 = arms
    paired = [compare(q1, k1, judge=True), compare(q2, k2, judge=True)]
    order = [q1, k1, k2, q2]
    for (_, left), (_, right) in zip(order, order[1:]):
        if (
            left["host_samples"]["last_sample_utc"]
            >= right["host_samples"]["first_sample_utc"]
        ):
            raise ValueError(
                "expected separate Qwen, Kanana, Kanana, Qwen host sampling intervals"
            )
    draws = [tuple(arm[0][cid] for arm in arms) for cid in cases]
    report = {
        "corpus_sha256": digest,
        "cases": len(cases),
        "observed_chronological_order": [summary["run"] for _, summary in order],
        "definition": "Each model has two observations per diary, one per order. Every timing cohort is held fixed across all four runs. Model-level p50/p95 use per-diary medians. Paired delta is Kanana minus Qwen on each identical diary, summarized afterward. It differs from subtracting two group medians.",
        "same_model_changed_case_ids": {
            "qwen": invariance(q1, q2),
            "kanana": invariance(k1, k2),
        },
        "all_disposition_ms": repeat_latencies(
            draws, lambda r: True, time_to_disposition
        ),
        "both_called_disposition_ms": repeat_latencies(
            draws, lambda r: r["judge_calls"], time_to_disposition
        ),
        "both_called_judge_ms": repeat_latencies(
            draws, lambda r: r["judge_calls"], lambda r: r["judge_ms"]
        ),
        "both_sent_ready_ms": repeat_latencies(
            draws, lambda r: r["sent"], lambda r: r["ready_ms"]
        ),
        "both_called_and_sent_ready_ms": repeat_latencies(
            draws, lambda r: r["sent"] and r["judge_calls"], lambda r: r["ready_ms"]
        ),
        "pair_checks": {
            p["pair"][1]: {
                k: p[k]
                for k in (
                    "pair",
                    "upstream_mismatches",
                    "cases_with_both_plans",
                    "common_called_identical_bundle",
                )
            }
            for p in paired
        },
        "runs": {
            s["run"]: {
                k: s[k]
                for k in (
                    "metadata",
                    "metrics",
                    "host_samples",
                    "raw_records_sha256",
                    "run_summary_sha256",
                    "errors_by_code",
                    "post_call_error_ids",
                    "prejudge_unsent_error_ids",
                )
            }
            for _, s in arms
        },
        "timings_by_diary": {
            rs[0]["id"]: [
                {
                    k: r[k]
                    for k in (
                        "judge_calls",
                        "judge_ms",
                        "detector_ms",
                        "total_ms",
                        "ready_ms",
                        "held_ms",
                        "error",
                        "sent",
                        "held",
                    )
                    if k in r
                }
                for r in rs
            ]
            for rs in draws
        },
        "timings_by_diary_order": [s["run"] for _, s in arms],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
