"""Replay one frozen, pre-finalization abstention rule on saved synthetic decisions."""

import argparse
import hashlib
import json
import math
from pathlib import Path

from privmask.cli import output
from privmask.collision_review import collision_holds
from scripts.collision_review_experiment import policy_digest
from scripts.evaluate_diary_pipelines import SUITES, location, score_assignments
from scripts.score_diary_records import rescore


def replay(case, row):
    # Construct the decision before reading any ground truth or model answer.
    observed = [
        {k: p[k] for k in ("start", "end", "type", "surface")}
        for p in row.get("plans", [])
    ]
    held = collision_holds(case["registry"], observed)
    audited = rescore(case, row)
    before = {
        k: audited.get(k, False)
        for k in (
            "sent",
            "exact",
            "held",
            "fully_resolvable",
            "wrong_registered_id",
            "false_merge",
            "false_split",
        )
    }
    before["error"] = row.get("error")
    after = dict(before)
    if held and not before["error"]:
        # Propagate only the marked spans' abstention; remaining predictions count for/against the whole case.
        # Extra predicted spans must still fail exact-span scoring.
        predictions = {location(p): "extra-span" for p in row["plans"]}
        for gold, answer in zip(case["mentions"], audited["answers"]):
            pos = location(gold)
            if pos in predictions:
                predictions[pos] = answer
        for pos in held:
            predictions[pos] = None
        judged = score_assignments(
            case["mentions"], case["new_canonicals"], predictions
        )
        after.update(
            sent=False,
            held=True,
            **{
                k: judged[k]
                for k in ("exact", "wrong_registered_id", "false_merge", "false_split")
            },
        )
    return {
        "id": case["id"],
        "affected_spans": [list(p) for p in sorted(held)],
        "before": before,
        "after": after,
    }


def metrics(rows, phase):
    values = [row[phase] for row in rows]
    sent = [v for v in values if v["sent"]]
    wrong = sum(not v["exact"] for v in sent)
    return {
        "cases": len(values),
        "exact": sum(v["exact"] for v in values),
        "automatic": len(sent),
        "coverage": len(sent) / len(values),
        "incorrect_automatic": wrong,
        "conditional_auto_error": wrong / len(sent) if sent else None,
        "unnecessary_holds": sum(v["held"] and v["fully_resolvable"] for v in values),
        "held_on_truly_ambiguous_cases": sum(
            v["held"] and not v["fully_resolvable"] for v in values
        ),
        "exact_held_cases": sum(v["held"] and v["exact"] for v in values),
        "ambiguous_sent": sum(not v["fully_resolvable"] for v in sent),
        "sent_wrong_preexisting_identity": sum(v["wrong_registered_id"] for v in sent),
        "errors": sum(bool(v["error"]) for v in values),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--format", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    raw = args.suite.read_bytes().replace(b"\r\n", b"\n")
    digest, n = SUITES[args.suite.name]
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("suite mismatch")
    cases = {c["id"]: c for c in json.loads(raw)}
    meta = json.loads((args.run_dir / "summary.json").read_bytes())
    if meta["corpus_sha256"] != digest or len(cases) != n:
        raise ValueError("inconsistent evaluation")
    report = {
        "experiment": "offline replay; original model calls, results and timings unchanged",
        "policy": "hold each exact typed name shared by >=2 distinct confirmed registry identities; withhold document on any held span",
        "policy_sha256": policy_digest(),
        "corpus_sha256": digest,
        "model_sha256": meta["weights_sha256"],
        "format": args.format,
        "lanes": {},
    }
    for lane in ("gold", "ner"):
        if lane not in meta:
            continue
        original = json.loads((args.run_dir / f"cases-{lane}.json").read_bytes())[
            args.format
        ]
        if len(original) != n or set(cases) != {r["id"] for r in original}:
            raise ValueError("incomplete lane")
        rows = [replay(cases[r["id"]], r) for r in original]
        before = metrics(rows, "before")
        after = metrics(rows, "after")
        newly_held = [r for r in rows if r["before"]["sent"] and not r["after"]["sent"]]
        report["lanes"][lane] = {
            "before": before,
            "after": after,
            "coverage_floor": math.ceil(0.75 * before["automatic"]),
            "meets_relative_coverage_floor": after["automatic"]
            >= math.ceil(0.75 * before["automatic"]),
            "newly_held_previously_incorrect": [
                r["id"] for r in newly_held if not r["before"]["exact"]
            ],
            "newly_held_previously_correct": [
                r["id"] for r in newly_held if r["before"]["exact"]
            ],
            "remaining_incorrect_sent": [
                r["id"] for r in rows if r["after"]["sent"] and not r["after"]["exact"]
            ],
            "rows": rows,
        }
    output(report, args.out)


if __name__ == "__main__":
    main()
