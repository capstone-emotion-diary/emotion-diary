"""Recalculate the S26 primary results from anonymous rows, including error latency."""

import csv
import hashlib
import io
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path


def require(test, message):
    if not test:
        raise ValueError(message)


def distribution(values):
    return {"p50_ms": statistics.median(values), "p95_ms": sorted(values)[math.ceil(len(values) * .95) - 1]} if values else None


def summarize(csv_bytes):
    data = csv_bytes.replace(b"\r\n", b"\n")
    rows = list(csv.DictReader(io.StringIO(data.decode("ascii"))))
    require(len(rows) == 48, "Expected the first 48 primary attempts")
    parts = defaultdict(dict)
    for r in rows:
        i, arm = int(r["case"]), r["arm"]
        require(1 <= i <= 24 and arm in ("off", "on") and arm not in parts[i], "Invalid paired key")
        require(r["group"] in ("collision", "control") and r["status"] in ("error", "review_required", "auto_finalized"), "Invalid group/status")
        require(math.isfinite(float(r["elapsed_ms"])) and float(r["elapsed_ms"]) >= 0 and int(r["qwen_calls"]) >= 0, "Invalid timing")
        parts[i][arm] = r
    require(len(parts) == 24, "Expected 24 distinct cases")
    for k, pair in parts.items():
        require(set(pair) == {"on", "off"}, "Incomplete case")
        off, on = pair["off"], pair["on"]
        require(off["group"] == on["group"] and {off["order"],on["order"]} == {"1","2"}, "Unmatched group/order")
        require(off["same_initial"] == on["same_initial"] == "1", "Different paired initial states")
        for key in ("same_candidates", "same_spans", "same_plans", "same_mask"):
            require(off[key] == on[key] and off[key] in ("", "0", "1"), "Inconsistent equality flag")
        require((off["same_mask"] != "") == all(r["status"] == "auto_finalized" for r in pair.values()), "Invalid issued-pair denominator")
    out = {"anonymous_csv_lf_sha256": hashlib.sha256(data).hexdigest(), "primary_cases": 24,
           "primary_attempts": 48, "excluded_pilot_attempts": 8, "groups": {}}
    for group in ("collision", "control", "all"):
        pairs = [p for p in parts.values() if group == "all" or p["off"]["group"] == group]
        expected = 24 if group == "all" else 12
        require(len(pairs) == expected, "Incorrect stratum size")
        off_first = sum(p["off"]["order"] == "1" for p in pairs)
        require(off_first == len(pairs) // 2, "Unbalanced A/B order")
        g = out["groups"][group] = {"cases":len(pairs), "off_first":off_first}
        valid = [p for p in pairs if all(r["status"] != "error" for r in p.values())]
        for arm in ("off", "on"):
            rr = [p[arm] for p in pairs]
            g[arm] = {
                "attempts": len(rr), "timing_including_errors": distribution([float(r["elapsed_ms"]) for r in rr]),
                "timing_error_free_pairs": distribution([float(p[arm]["elapsed_ms"]) for p in valid]),
                "qwen_calls_all": sum(int(r["qwen_calls"]) for r in rr),
                "qwen_calls_error_free_pairs": sum(int(p[arm]["qwen_calls"]) for p in valid),
                "status": dict(Counter(r["status"] for r in rr)),
                "all_issued": sum(r["status"] == "auto_finalized" for r in rr),
                "roundtrip_ok_issued": sum(r["roundtrip"] == "1" for r in rr),
                "target_incomplete_issued": sum(r["target_incomplete"] == "1" for r in rr),
                "exact_target_span": sum(r["target_exact"] == "1" for r in rr),
                "target_exact_held": sum(r["target_held"] == "1" for r in rr),
                "target_exact_correct_profile": sum(r["correct_profile"] == "1" for r in rr),
            }
        before = g["off"]["timing_including_errors"]["p50_ms"]
        after = g["on"]["timing_including_errors"]["p50_ms"]
        g.update(error_free_pairs=len(valid), pairs_with_error=len(pairs)-len(valid),
                 same_status_pairs=sum(p["off"]["status"] == p["on"]["status"] for p in pairs),
                 same_status_error_free_pairs=sum(p["off"]["status"] == p["on"]["status"] for p in valid),
                 one_payload_error_free_pairs=sum((p["off"]["status"] == "auto_finalized") !=
                     (p["on"]["status"] == "auto_finalized") for p in valid),
                 paired_saving_p50_ms=statistics.median(float(p["off"]["elapsed_ms"])-float(p["on"]["elapsed_ms"]) for p in pairs),
                 p50_reduction_pct=100*(1-after/before) if before else None)
        for metric in ("same_candidates","same_spans","same_plans","same_mask"):
            assessed=[p["off"][metric] for p in pairs if p["off"][metric] != ""]
            g[metric] = {"matched":assessed.count("1"), "comparable":len(assessed)}
    return out


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    got = summarize((here / "s26-primary.csv").read_bytes())
    target = json.loads((here / "s26-summary.json").read_bytes())["results"]
    require(got == target, "Android summary does not match the published primary evidence")
    print("Verified both conditions on 24 distinct primary S26 cases.")
