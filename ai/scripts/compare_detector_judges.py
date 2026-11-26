"""Paired detector and identity-judge comparison from frozen, issued diary records."""

import argparse
import csv
import hashlib
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from privmask.protocol import TOKEN
from scripts.compare_confirmation_runs import times
from scripts.evaluate_diary_pipelines import SUITES, summarize
from scripts.score_diary_records import rescore


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def span_key(mention):
    return mention["type"], mention["start"], mention["end"]


def coverage(case, spans):
    """Compare code-point coverage separately from exact location and entity type."""
    protected = [m for m in case["mentions"] if m["source"] != "reference"]
    spans = {tuple(s) for s in spans}
    covered = set()
    for _, start, end in spans:
        if not 0 <= start < end <= len(case["text"]):
            raise ValueError(f"invalid observed span {case['id']}")
        covered.update(range(start, end))
    counts = Counter(cases=1, protected=len(protected), predicted=len(spans))
    annotated = {i for m in case["mentions"] for i in range(m["start"], m["end"])}
    extra = covered - annotated
    counts["extra_covered_chars_outside_all_gold"] = len(extra)
    counts["cases_extra_covered_chars_outside_all_gold"] = bool(extra)
    by_type = defaultdict(Counter)
    for kind, _, _ in spans:
        by_type[kind]["predicted"] += 1
    gaps = []
    for m in protected:
        at = span_key(m)
        by_type[at[0]]["protected"] += 1
        missing = sum(i not in covered for i in range(at[1], at[2]))
        if missing:
            how = "whole_visible" if missing == at[2] - at[1] else "part_visible"
            counts[how] += 1
            by_type[at[0]][how] += 1
            gaps.append([*at, how, missing])
        else:
            counts["fully_covered"] += 1
            by_type[at[0]]["fully_covered"] += 1
        counts["exact_typed"] += at in spans
        by_type[at[0]]["exact_typed"] += at in spans
    refs = {span_key(m) for m in case["mentions"] if m["source"] == "reference"}
    counts["reference_predictions"] += len(refs & spans)
    counts["cases_with_any_gap"] += bool(gaps)
    counts["cases_with_whole_visible"] += any(g[3] == "whole_visible" for g in gaps)
    counts["cases_with_part_visible"] += any(g[3] == "part_visible" for g in gaps)
    return counts, gaps, by_type


def add_coverage(streams, types, stage, counts, by_type):
    streams[stage].update(counts)
    for kind, tally in by_type.items():
        types[stage][kind].update(tally)


def time_to_disposition(row):
    if row["sent"]:
        return row["ready_ms"]
    return row["held_ms"] if row.get("held") else row["total_ms"]


def host_samples(folder):
    files = list(folder.glob("*.host.csv"))
    if not files:
        return None
    if len(files) != 1:
        raise ValueError(f"ambiguous host samples in {folder.name}")
    with files[0].open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    temps = [float(r["gpuTempC"]) for r in rows]
    return {
        "samples": len(rows),
        "csv_sha256": sha(files[0]),
        "first_sample_utc": rows[0]["timestamp"],
        "last_sample_utc": rows[-1]["timestamp"],
        "first_gpu_temp_c": temps[0],
        "median_gpu_temp_c": statistics.median(temps),
        "peak_gpu_temp_c": max(temps),
        "min_free_host_ram_mib": min(int(r["ramFreeMiB"]) for r in rows),
        "min_free_gpu_mib": min(int(r["gpuFreeMiB"]) for r in rows),
    }


def read_arm(folder, cases, digest):
    meta = read(folder / "summary.json")
    records = read(folder / "cases-ner.json")
    if meta["corpus_sha256"] != digest or len(records) != 1 or "ner" not in meta:
        raise ValueError(f"incomplete or unpaired source in {folder.name}")
    offload = meta["offload"]
    if not (
        offload["offloaded_layers"] == offload["total_layers"] > 0
        and "4070 SUPER" in offload["device_log"]
    ):
        raise ValueError(f"unverified GPU offload in {folder.name}")
    ((mode, raw),) = records.items()
    if len(raw) != len(cases) or [r["id"] for r in raw] != list(cases):
        raise ValueError(f"missing, duplicate or reordered cases in {folder.name}")
    streams = {
        "raw_detector": Counter(),
        "prepared_cases_with_plans": Counter(),
        "sent_payload": Counter(),
    }
    types = {stage: defaultdict(Counter) for stage in streams}
    rows, evidence, errors, changes = {}, {}, Counter(), []
    for original in raw:
        cid = original["id"]
        case = cases[cid]
        row = rescore(case, original)
        rows[cid] = row
        if any(
            row.get(k) != original.get(k)
            for k in (
                "exact",
                "roundtrip_ok",
                "wrong_registered_id",
                "false_merge",
                "false_split",
                "issued_tokens",
                "gold_restore_ok",
            )
        ):
            changes.append(cid)
        if row["fully_resolvable"] != all(
            m["target"] is not None for m in case["mentions"]
        ):
            raise ValueError(f"resolvability disagrees in {cid}")
        if row["judge_calls"] not in (0, 1) or bool(row["judge_calls"]) != bool(
            row["bundle_hash"]
        ):
            raise ValueError(f"unverifiable candidate input in {cid}")
        if row.get("error"):
            errors[row["error"]] += 1
        if row["sent"] and row.get("held"):
            raise ValueError(f"held document was recorded as sent: {cid}")
        if not row["sent"] and any(k in row for k in ("masked_text", "issued_tokens")):
            raise ValueError(f"unexpected payload for an unsent case: {cid}")
        if "detector_spans" not in row:
            raise ValueError(
                f"raw detector evidence required even on early errors: {cid}"
            )
        spans = row["detector_spans"]
        entry = {
            "detector_spans": spans,
            "bundle_sha256": row["bundle_hash"],
            "sent": row["sent"],
            "held": row.get("held", False),
            "error": row.get("error"),
            "exact": row["exact"],
        }
        entry.update(
            {
                k: row[k]
                for k in (
                    "judge_calls",
                    "detector_ms",
                    "prepare_ms",
                    "judge_ms",
                    "ready_ms",
                    "held_ms",
                    "finalize_ms",
                    "restore_ms",
                    "total_ms",
                    "error_stage",
                    "wrong_registered_id",
                    "false_merge",
                    "false_split",
                    "comparable_restore",
                    "gold_restore_ok",
                )
                if k in row
            }
        )
        if spans is not None:
            counts, entry["raw_gaps"], by_type = coverage(case, spans)
            add_coverage(streams, types, "raw_detector", counts, by_type)
        elif not row.get("error"):
            raise ValueError(f"no detector output or error in {cid}")
        plans = row.get("plans")
        if plans is not None:
            observed = [span_key(p) for p in plans]
            for p in plans:
                if case["text"][p["start"] : p["end"]] != p["surface"]:
                    raise ValueError(f"raw surface mismatch: {cid}")
            counts, gaps, by_type = coverage(case, observed)
            add_coverage(streams, types, "prepared_cases_with_plans", counts, by_type)
            entry["prepared_spans"] = observed
            if row["sent"]:
                add_coverage(streams, types, "sent_payload", counts, by_type)
                entry.update(
                    visible_in_payload=gaps,
                    issued_tokens=[
                        m.group() for m in TOKEN.finditer(row["masked_text"])
                    ],
                )
        evidence[cid] = entry
    mismatched_metrics = [
        k
        for k, v in summarize(list(rows.values())).items()
        if meta["ner"][mode].get(k) != v
    ]
    if changes or mismatched_metrics:
        raise ValueError(
            f"issued-payload audit disagreement in {folder.name}: {changes}, {mismatched_metrics}"
        )
    all_rows = list(rows.values())
    called = [r for r in all_rows if r["judge_calls"]]
    sent = [r for r in all_rows if r["sent"]]
    preerrors = [
        r for r in all_rows if r.get("error") and not r["judge_calls"] and not r["sent"]
    ]
    wrong_auto = [r for r in sent if not r["exact"]]
    summary = {
        "run": folder.name,
        "raw_records_sha256": sha(folder / "cases-ner.json"),
        "run_summary_sha256": sha(folder / "summary.json"),
        "host_samples": host_samples(folder),
        "metadata": {
            k: meta.get(k)
            for k in (
                "model",
                "weights_sha256",
                "frontend",
                "ner_identity",
                "encoder",
                "offload",
                "runtime_settings",
                "collision_review",
                "collision_policy_sha256",
                "duty_percent",
                "initialization",
                "judges",
                "native_template_check",
                "judge_family",
                "command",
            )
        },
        "mode": mode,
        "metrics": meta["ner"][mode],
        "privacy": streams,
        "privacy_by_type": types,
        "raw_detector_no_output_ids": [
            r["id"] for r in all_rows if r["detector_spans"] is None
        ],
        "raw_detector_no_output_positive_cases": sum(
            r["detector_spans"] is None
            and any(m["source"] != "reference" for m in cases[r["id"]]["mentions"])
            for r in all_rows
        ),
        "protected_in_corpus": sum(
            m["source"] != "reference"
            for case in cases.values()
            for m in case["mentions"]
        ),
        "errors_by_code": errors,
        "prejudge_unsent_errors": len(preerrors),
        "prejudge_unsent_error_ids": [r["id"] for r in preerrors],
        "prejudge_errors_on_fully_resolvable": sum(
            r["fully_resolvable"] for r in preerrors
        ),
        "post_call_errors_by_code": Counter(
            r["error"] for r in called if r.get("error")
        ),
        "post_call_error_ids": [r["id"] for r in called if r.get("error")],
        "post_call_errors_after_issue": [
            r["id"] for r in called if r.get("error") and r["sent"]
        ],
        "normal_holds": sum(
            r.get("held", False) and not r.get("error") for r in all_rows
        ),
        "wrong_auto_case_ids": [r["id"] for r in wrong_auto],
        "wrong_auto_with_wrong_span_set": sum(
            not r.get("correct_spans") for r in wrong_auto
        ),
        "wrong_auto_with_exact_span_set": sum(
            bool(r.get("correct_spans")) for r in wrong_auto
        ),
        "all_disposition_including_error_ms": times(
            [time_to_disposition(r) for r in all_rows]
        ),
        "called_disposition_ms": times([time_to_disposition(r) for r in called]),
        "called_judge_ms": times([r["judge_ms"] for r in called]),
        "sent_ready_ms": times([r["ready_ms"] for r in sent]),
        "detector_ms": times(
            [r["detector_ms"] for r in all_rows if r.get("detector_ms") is not None]
        ),
        "evidence": evidence,
    }
    return rows, summary


def paired_times(pairs, measured):
    return {
        "left": times([measured(a) for a, _ in pairs]),
        "right": times([measured(b) for _, b in pairs]),
        "right_minus_left": times([measured(b) - measured(a) for a, b in pairs]),
    }


def error_before_call(row):
    return row.get("error") if not row["judge_calls"] else None


def compare(left, right, *, judge):
    rows_a, arm_a = left
    rows_b, arm_b = right
    ma, mb = arm_a["metadata"], arm_b["metadata"]
    shared_keys = [
        "encoder",
        "collision_review",
        "collision_policy_sha256",
        "runtime_settings",
        "duty_percent",
    ]
    shared_keys += (
        ["ner_identity", "frontend"] if judge else ["weights_sha256", "judges"]
    )
    if arm_a["mode"] != arm_b["mode"] or any(ma[k] != mb[k] for k in shared_keys):
        raise ValueError(
            f"mismatched comparison settings: {[k for k in shared_keys if ma[k] != mb[k]]}"
        )
    changed = "weights_sha256" if judge else "ner_identity"
    if ma[changed] == mb[changed]:
        raise ValueError(f"expected different {changed} in this comparison")
    pairs = [(r, rows_b[cid]) for cid, r in rows_a.items()]
    mismatch = {
        "raw_detector": [],
        "model_input_or_call": [],
        "observed_prepared_spans": [],
        "prejudge_error": [],
    }
    for a, b in pairs:
        cid = a["id"]
        if a["detector_spans"] != b["detector_spans"]:
            mismatch["raw_detector"].append(cid)
        if a["bundle_hash"] != b["bundle_hash"] or a["judge_calls"] != b["judge_calls"]:
            mismatch["model_input_or_call"].append(cid)
        if (
            "plans" in a
            and "plans" in b
            and [span_key(p) for p in a["plans"]] != [span_key(p) for p in b["plans"]]
        ):
            mismatch["observed_prepared_spans"].append(cid)

        if error_before_call(a) != error_before_call(b):
            mismatch["prejudge_error"].append(cid)
    if judge and any(mismatch.values()):
        raise ValueError(
            f"judge-only comparison has unequal upstream input: {mismatch}"
        )
    sent = [(a, b) for a, b in pairs if a["sent"] and b["sent"]]
    calls = [(a, b) for a, b in pairs if a["judge_calls"] and b["judge_calls"]]

    def transition(p):
        return {
            "gained": [a["id"] for a, b in pairs if not p(a) and p(b)],
            "lost": [a["id"] for a, b in pairs if p(a) and not p(b)],
        }

    return {
        "pair": [arm_a["run"], arm_b["run"]],
        "cases": len(pairs),
        "upstream_mismatches": mismatch,
        "cases_with_both_plans": sum("plans" in a and "plans" in b for a, b in pairs),
        "common_called_identical_bundle": sum(
            a["bundle_hash"] == b["bundle_hash"] for a, b in calls
        ),
        "exact": transition(lambda r: r["exact"]),
        "wrong_automatic": transition(lambda r: r["sent"] and not r["exact"]),
        "leak": transition(lambda r: bool(r.get("exposed_spans"))),
        "both_sent_exposure": {
            role: {
                "cases": len(sent),
                "cases_with_any_exposure": sum(
                    bool(pair[i].get("exposed_spans")) for pair in sent
                ),
                "exposed_mentions": sum(
                    len(pair[i].get("exposed_spans", [])) for pair in sent
                ),
            }
            for i, role in enumerate(("left", "right"))
        },
        "all_disposition_ms": paired_times(pairs, time_to_disposition),
        "called_both_judge_ms": paired_times(calls, lambda r: r["judge_ms"]),
        "called_both_disposition_ms": paired_times(calls, time_to_disposition),
        "both_sent_ready_ms": paired_times(sent, lambda r: r["ready_ms"]),
        "both_called_and_sent_ready_ms": paired_times(
            [(a, b) for a, b in sent if a["judge_calls"] and b["judge_calls"]],
            lambda r: r["ready_ms"],
        ),
    }


def choose_detector(current, challenger):
    def criteria(arm):
        metrics = arm["metrics"]
        return (
            metrics["raw_leak_cases"],
            metrics["raw_leaked_mentions"],
            arm["privacy"]["raw_detector"]["cases_with_any_gap"]
            + arm["raw_detector_no_output_positive_cases"],
            -(metrics["auto"] - metrics["wrong_auto"]),
        )

    a, b = current[1], challenger[1]
    selected = b if criteria(b) < criteria(a) else a
    return {
        "selected": selected["run"],
        "rank_components": [
            "issued documents with any exposure",
            "issued mentions exposed",
            "raw detection documents with incomplete protection",
            "negative correct automatic count",
        ],
        "current": list(criteria(a)),
        "challenger": list(criteria(b)),
        "tie_priority": "current",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--suite",
        type=Path,
        default=Path("evaluation/pipeline-selection/confirmation-diary-120-v1.json"),
    )
    parser.add_argument("--current-qwen", type=Path, required=True)
    parser.add_argument("--challenger-qwen", type=Path, required=True)
    parser.add_argument("--chosen-qwen", type=Path)
    parser.add_argument("--chosen-kanana", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if bool(args.chosen_qwen) != bool(args.chosen_kanana):
        parser.error("supply both models for the selected detector")
    raw = args.suite.read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(raw).hexdigest()
    expected, count = SUITES[args.suite.name]
    cases = {c["id"]: c for c in json.loads(raw)}
    if digest != expected or len(cases) != count or count != 120:
        raise ValueError("expected the frozen 120 diaries")
    cache = {}

    def get(path):
        root = path.resolve()
        if root not in cache:
            cache[root] = read_arm(root, cases, digest)
        return cache[root]

    report = {
        "corpus_sha256": digest,
        "cases": len(cases),
        "definitions": {
            "sent": "The local engine finalized a sendable payload; this bench does not send it to a cloud.",
            "exact": "All gold mention types, bounds and identity assignments, including abstentions and new clusters, agree.",
            "privacy": "Gold names and contacts only. Full or partial visibility counts uncovered input code points. Pronouns are scored for linking, excluded from protected-span coverage.",
            "raw_detector": "Before known alias repair, references, candidate retrieval or judge. Its denominator excludes detector failures without returned spans; these IDs are listed.",
            "wrong_auto": "Every finalized document failing exact. Wrong existing identity, merge, split and visibility flags can overlap.",
            "timing": "Milliseconds. Includes all 120 local outcomes for call-to-disposition. Sent cases end at finalize, normal holds at pending, errors at return. Judge time includes the model transport. P95 uses nearest rank.",
            "candidate_check": "SHA-256 of original text and ordered targets/candidates, including IDs, labels, aliases, retrieval scores and contexts. No-call cases compare actual detector output and early error code.",
        },
        "detector_comparison": compare(
            get(args.current_qwen), get(args.challenger_qwen), judge=False
        ),
        "stage1_selection": choose_detector(
            get(args.current_qwen), get(args.challenger_qwen)
        ),
    }
    if args.chosen_qwen:
        selected = (
            get(args.current_qwen)
            if report["stage1_selection"]["selected"]
            == get(args.current_qwen)[1]["run"]
            else get(args.challenger_qwen)
        )
        chosen = get(args.chosen_qwen)
        if (
            selected[1]["metadata"]["weights_sha256"]
            != chosen[1]["metadata"]["weights_sha256"]
        ):
            raise ValueError(
                "judge comparison reference is not the selected Qwen weights"
            )
        if any(
            (r["detector_spans"], r["bundle_hash"], error_before_call(r))
            != (
                chosen[0][cid]["detector_spans"],
                chosen[0][cid]["bundle_hash"],
                error_before_call(chosen[0][cid]),
            )
            for cid, r in selected[0].items()
        ):
            raise ValueError(
                "judge comparison deviates from selected detector or candidates"
            )
        report["judge_comparison"] = compare(
            chosen, get(args.chosen_kanana), judge=True
        )
    report["runs"] = {value["run"]: value for _, value in cache.values()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
