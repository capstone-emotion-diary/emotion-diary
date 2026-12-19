"""Recompute PC benchmark scores from the published anonymous counts. Python 3.11+."""

import argparse
import csv
import gzip
import hashlib
import json
import math
import statistics
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def rows(name):
    path = HERE / name
    opener = gzip.open if name.endswith(".gz") else open
    with opener(path, mode="rt", encoding="ascii", newline="") as stream:
        return list(csv.DictReader(stream))


def evidence_hash(name):
    data = (HERE / name).read_bytes()
    if name.endswith(".csv"):
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def total(items, field):
    return sum(int(r[field]) for r in items if r[field] != "")


def delay(items, field):
    values = sorted(float(r[field]) for r in items)
    return {"p50_ms": round(statistics.median(values), 6),
            "p95_ms": round(values[math.ceil(0.95 * len(values)) - 1], 6)}


def rate(n, d):
    return None if d == 0 else round(100 * n / d, 6)


def check_design(items, arms, expected):
    pairs = {(r["doc"], r["arm"]) for r in items}
    docs = {d for d, _ in pairs}
    if len(docs) != expected or len(pairs) != len(items) or pairs != {(d, a) for d in docs for a in arms}:
        raise ValueError("Incomplete or duplicated paired design")


def detection(items):
    arm_names = ["pre10_fp32", "combined10_fp32", "integrated_fp32", "integrated_int8", "klue_fp32"]
    check_design(items, arm_names, 600)
    result = {}
    for arm in arm_names:
        arm_rows = [r for r in items if r["arm"] == arm]
        if set(Counter((r["genre"], r["positive"]) for r in arm_rows).values()) != {100}:
            raise ValueError("Wrong stratum sizes")
        def score(subset, tags):
            g, p, exact, full, part = [
                sum(total(subset, t + "_" + suffix) for t in tags)
                for suffix in ("gold", "pred", "exact", "full", "partial")]
            return {"gold": g, "tp": exact, "fp": p - exact, "fn": g - exact,
                    "precision_pct": rate(exact, p), "recall_pct": rate(exact, g),
                    "f1_pct": rate(2 * exact, p + g), "full": full, "partial": part,
                    "uncovered": g - full - part, "full_pct": rate(full, g)}
        result[arm] = {"docs": len(arm_rows), **score(arm_rows, ("p", "o")), **delay(arm_rows, "ms"),
                       "by_type": {tag: score(arm_rows, [tag]) for tag in ("p", "o")},
                       "by_genre": {genre: score([r for r in arm_rows if r["genre"] == genre], ("p", "o"))
                                    for genre in ("online", "news", "spoken")},
                       "errors": total(arm_rows, "err"), "hit_chars": total(arm_rows, "hit_chars"),
                       "target_chars": total(arm_rows, "target_chars"), "outside_chars": total(arm_rows, "outside_chars"),
                       "over_chars": total(arm_rows, "over_chars"),
                       "negative_docs_with_prediction": sum(r["positive"] == "0" and
                           int(r["p_pred"]) + int(r["o_pred"]) > 0 for r in arm_rows)}
        if arm == "integrated_fp32":
            result[arm].update(same_as_initial_docs=total(arm_rows, "same_initial"),
                               changed_from_pr10_docs=600 - total(arm_rows, "same_pr10"),
                               factorial_comparisons_all_match_docs=sum(r["boundary_checks"] == "15" for r in arm_rows))
    return result


def alias(items):
    check_design(items, ("before", "after"), 20)
    out = {}
    for arm in ("before", "after"):
        selected = [r for r in items if r["arm"] == arm]
        issued = [r for r in selected if r["status"] == "auto_finalized"]
        out[arm] = {"docs": len(selected), "status": dict(Counter(r["status"] for r in selected)),
                    "prepared_exact": total(selected, "prepared_target_exact"),
                    "issued_target_fully_covered": total(issued, "issued_target_full"),
                    "issued_id_exact": total(issued, "issued_id_exact"), "issued_gold": total(issued, "issued_gold"),
                    "issued_incomplete": total(issued, "issued_incomplete"), "issued_partial": total(issued, "issued_partial"),
                    "expanded_holds": total(selected, "expanded_holds"), **delay(selected, "ready_ms")}
    return out


def early(items):
    check_design(items, ("off", "on"), 24)
    out = {}
    for group in ("collision", "control", "all"):
        selected = [r for r in items if r["group"] == group or group == "all"]
        table = {}
        for arm in ("off", "on"):
            part = [r for r in selected if r["arm"] == arm]
            table[arm] = {"docs": len(part), "calls": total(part, "judge_calls"),
                          "early": total(part, "early"), "outcome": dict(Counter(r["outcome"] for r in part)),
                          "exposed": total(part, "exposed"), "wrong_id": total(part, "wrong_id"), **delay(part, "ready_ms")}
        off, on = table["off"]["p50_ms"], table["on"]["p50_ms"]
        off_rows = {r["doc"]: r for r in selected if r["arm"] == "off"}
        on_rows = {r["doc"]: r for r in selected if r["arm"] == "on"}
        table.update(p50_reduction_pct=rate(off - on, off), paired_saving_p50_ms=round(statistics.median(
            float(off_rows[i]["ready_ms"]) - float(on_rows[i]["ready_ms"]) for i in off_rows), 6),
            changed_outcome=sum(r["outcome"] != on_rows[i]["outcome"] for i, r in off_rows.items()),
            changed_masked=sum(r["same_masked_output"] != "1" for r in off_rows.values()),
            changed_review=sum(r["same_review"] != "1" for r in off_rows.values()))
        out[group] = table
    return out


def intervals(items, before, after):
    import numpy as np

    cells = []
    for genre in ("online", "news", "spoken"):
        for positive in ("1", "0"):
            group = [r for r in items if r["genre"] == genre and r["positive"] == positive]
            pair = []
            for arm in (before, after):
                values = []
                for r in group:
                    if r["arm"] == arm:
                        values.append([int(r["p_" + k]) + int(r["o_" + k]) for k in ("exact", "pred", "gold", "full")]
                                      + [float(r["ms"])])
                pair.append(values)
            cells.append(np.stack(pair, axis=1))
    def scores(x):
        t = x.sum(axis=0)
        f1 = 2 * t[:, 0] / (t[:, 1] + t[:, 2])
        cover = t[:, 3] / t[:, 2]
        med = np.median(x[:, :, 4], axis=0)
        return [100 * (f1[1] - f1[0]), 100 * (cover[1] - cover[0]), 100 * (1 - med[1] / med[0])]
    rand = np.random.default_rng(20261210)
    boot = [scores(np.concatenate([g[rand.integers(len(g), size=len(g))] for g in cells])) for _ in range(4000)]
    print(before, after, "F1 pp, full coverage pp, p50 reduction %")
    print(np.round(np.c_[scores(np.concatenate(cells)), np.percentile(boot, [2.5, 97.5], axis=0).T], 4))


def main():
    parse = argparse.ArgumentParser(description=__doc__)
    parse.add_argument("--print", action="store_true", dest="print_summary")
    parse.add_argument("--intervals", action="store_true", help="also recompute paired percentile CIs (NumPy)")
    args = parse.parse_args()
    evidence = ["detection.csv.gz", "alias.csv", "early-hold.csv"]
    hashes = {n: evidence_hash(n) for n in evidence}
    summary = {"evidence_sha256": hashes, "detection": detection(rows(evidence[0])),
               "alias": alias(rows(evidence[1])), "early_hold": early(rows(evidence[2]))}
    if args.print_summary:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        if summary != json.loads((HERE / "pc-summary.json").read_bytes()):
            raise SystemExit("Evidence and published summary differ")
        print("Verified detection (600 documents), alias recovery (20), and early hold (24).")
    if args.intervals:
        for before, after in (("combined10_fp32", "integrated_fp32"), ("klue_fp32", "integrated_fp32"),
                              ("integrated_fp32", "integrated_int8")):
            intervals(rows(evidence[0]), before, after)


if __name__ == "__main__":
    main()
