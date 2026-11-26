"""Summarize paired S26 decisions with the production Python identity validator."""

import argparse
import hashlib
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nano"))
from score import score_report as score_decisions


def summarize(raw, fixtures, paired_bytes):
    if (
        raw["status"] != "complete"
        or raw["fixtureSha256"] != hashlib.sha256(paired_bytes).hexdigest()
    ):
        raise ValueError("incomplete or unexpected benchmark")
    trials = [row for row in raw["samples"] if not row["warmup"]]
    repetitions = raw["repetitions"]
    expected = {
        (row["case"], rep)
        for row in json.loads(paired_bytes)
        for rep in range(1, repetitions + 1)
    }
    if (
        len(trials) != len(expected)
        or {(r["case"], r["pass"]) for r in trials} != expected
    ):
        raise ValueError("incomplete or duplicate timing rows")
    results = {}
    for kind in ("full", "staged"):
        rows = []
        for item in trials:
            form, case = item["case"].split("-", 1)
            if form == kind:
                # On the device, the adapter restores short handles before saving.
                rows.append(
                    {
                        "case": case,
                        "repetition": item["pass"],
                        "ok": "response" in item,
                        "format": "full",
                        "totalJudgeMs": item.get("judgeMs"),
                        "response": item.get("response"),
                    }
                )
        checks = score_decisions({"state": "completed", "samples": rows}, fixtures)
        if not checks["complete"]:
            raise ValueError("missing scored fixture")
        for trial in checks["samples"]:
            key = f"{kind}-{trial['case']}"
            result = results.setdefault(
                key, {"milliseconds": [], "goldAndValidated": 0, "routes": []}
            )
            result["milliseconds"].append(trial["judgeMs"])
            result["goldAndValidated"] += int(trial["validated"] and trial["goldExact"])
            result["routes"].append(
                next(
                    r["route"]
                    for r in trials
                    if r["case"] == key and r["pass"] == trial["repetition"]
                )
            )
    for result in results.values():
        result["medianMs"] = statistics.median(result["milliseconds"])
    return {
        "raw": raw,
        "results": results,
        "scope": "Identity judge only, fixed synthetic spans and candidates",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("raw", "fixtures", "paired", "out"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    data = summarize(
        json.loads(args.raw.read_bytes()),
        json.loads(args.fixtures.read_bytes()),
        args.paired.read_bytes(),
    )
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
