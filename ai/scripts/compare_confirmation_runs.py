"""Compare paired, held-out GPU runs from the user's point of view."""

import argparse
import hashlib
import json
import math
import statistics
from collections import Counter
from pathlib import Path

ARMS = ("control", "selected", "guarded", "small-guarded")


def load(path):
    return json.loads(path.read_bytes())


def decision_ms(row):
    return row["ready_ms"] if row["sent"] else row["held_ms"]


def times(values):
    values = sorted(values)
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "p50": round(statistics.median(values), 2),
        "p95_nearest_rank": round(values[math.ceil(0.95 * len(values)) - 1], 2),
    }


def tally(rows):
    return {
        "n": len(rows),
        "exact": sum(r["exact"] for r in rows),
        "sent": sum(r["sent"] for r in rows),
        "wrong_sent": sum(r["sent"] and not r["exact"] for r in rows),
        "exposed": sum(bool(r.get("exposed_spans")) for r in rows),
        "held": sum(r.get("held", False) for r in rows),
    }


def conditions(case):
    mentions = case["mentions"]
    return {
        "resolvable": all(m["target"] is not None for m in mentions),
        "must_hold": any(m["target"] is None for m in mentions),
        "no_mentions": not mentions,
        "organizations": any(m["type"] == "ORGANIZATION" for m in mentions),
        "contacts": any(m["source"] == "contact" for m in mentions),
        "references": any(m["source"] == "reference" for m in mentions),
        "multiple_mentions": len(mentions) > 1,
    }


def compare(left, right):
    pairs = [(r, right[cid]) for cid, r in left.items()]
    sent = [(a, b) for a, b in pairs if a["sent"] and b["sent"]]
    decided = [(a, b) for a, b in pairs if "error" not in a and "error" not in b]
    return {
        "n": len(pairs),
        "exact_gained": sum(not a["exact"] and b["exact"] for a, b in pairs),
        "exact_lost": sum(a["exact"] and not b["exact"] for a, b in pairs),
        "now_held_previously_wrong_sent": sum(
            a["sent"] and not a["exact"] and b.get("held", False) for a, b in pairs
        ),
        "now_held_previously_correct_sent": sum(
            a["sent"] and a["exact"] and b.get("held", False) for a, b in pairs
        ),
        "decision_ms_delta_right_minus_left": times(
            decision_ms(b) - decision_ms(a) for a, b in decided
        ),
        "both_sent_left_ready_ms": times([a["ready_ms"] for a, _ in sent]),
        "both_sent_right_ready_ms": times([b["ready_ms"] for _, b in sent]),
        "both_sent_paired_delta_ms": times(
            [b["ready_ms"] - a["ready_ms"] for a, b in sent]
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    digest = hashlib.sha256(args.suite.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    cases = {c["id"]: c for c in load(args.suite)}
    if len(cases) != 120:
        raise ValueError("Expected 120 independent diaries")
    cohorts = {cid: conditions(c) for cid, c in cases.items()}
    report = {
        "suite_sha256": digest,
        "cases": len(cases),
        "arms": {},
        "comparisons": {},
    }
    data = {}
    for name in ARMS:
        directory = args.runs / ("confirm120-" + name)
        arm = load(directory / "summary.json")
        raw = directory / "cases-ner.json"
        modes = load(raw)
        if arm["corpus_sha256"] != digest or len(modes) != 1:
            raise ValueError(f"Unexpected suite or multiple formats in {name}")
        ((mode, rows),) = modes.items()
        indexed = {r["id"]: r for r in rows}
        if list(indexed) != list(cases) or len(rows) != len(cases):
            raise ValueError(f"Missing, duplicate, or reordered diaries in {name}")
        offload = arm["offload"]
        if (
            offload["total_layers"] != offload["offloaded_layers"]
            or "4070 SUPER" not in offload["device_log"]
        ):
            raise ValueError(f"GPU offload could not be verified in {name}")
        data[name] = indexed
        report["arms"][name] = {
            "mode": mode,
            "model_sha256": arm["weights_sha256"],
            "frontend": arm["frontend"],
            "collision_review": arm["collision_review"],
            "runtime_settings": arm["runtime_settings"],
            "raw_sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
            "metrics": arm["ner"][mode],
            "errors_by_code": dict(Counter(r["error"] for r in rows if "error" in r)),
            "all_decision_ms": times(
                [decision_ms(r) for r in rows if "error" not in r]
            ),
            "cohorts": {
                k: tally([r for cid, r in indexed.items() if cohorts[cid][k]])
                for k in next(iter(cohorts.values()))
            },
            "exposed_case_ids": [r["id"] for r in rows if r.get("exposed_spans")],
        }
    for left, right in (
        ("control", "selected"),
        ("selected", "guarded"),
        ("control", "guarded"),
        ("guarded", "small-guarded"),
        ("control", "small-guarded"),
    ):
        report["comparisons"][f"{left}_to_{right}"] = compare(data[left], data[right])
    profiles = [v["runtime_settings"] for v in report["arms"].values()]
    if any(p != profiles[0] for p in profiles):
        raise ValueError(
            "Held-out pipelines used different CPU, memory or batch settings"
        )
    args.out.write_bytes(
        (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode()
    )


if __name__ == "__main__":
    main()
