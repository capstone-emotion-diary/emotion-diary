"""Summarize paired native CUDA runs. Usage: python summarize_prefix_grammar.py raw.jsonl."""

import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path


def summarize(path):
    events = [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line
    ]
    meta = next(row for row in events if row["event"] == "environment")
    samples = [row for row in events if row["event"] == "measured"]
    repetitions = meta["repetitions"]
    paired = defaultdict(dict)
    groups = defaultdict(list)
    for row in samples:
        condition = (row["cache"], row["greedy_first"])
        block = (row["case"], row["format"], row["rep"])
        if condition in paired[block]:
            raise ValueError("duplicate condition")
        paired[block][condition] = row
        groups[(row["case"], row["format"], *condition)].append(row)
    if len(paired) != 4 * repetitions or any(
        len(block) != 4 for block in paired.values()
    ):
        raise ValueError("incomplete paired design")

    metrics = (
        "total_ms",
        "first_token_ms",
        "prefill_ms",
        "decode_ms",
        "sample_ms",
        "restore_ms",
    )
    table = []
    for (case, fmt, cache, greedy), rows in sorted(groups.items()):
        controls = [paired[case, fmt, row["rep"]][False, False] for row in rows]
        if len(rows) != repetitions:
            raise ValueError("missing repetitions")
        token_equal = [
            a["output_tokens_with_eog"] == b["output_tokens_with_eog"]
            for a, b in zip(rows, controls, strict=True)
        ]
        decision_equal = [
            json.loads(a["response"]) == json.loads(b["response"])
            for a, b in zip(rows, controls, strict=True)
        ]
        wins = [
            b["total_ms"] - a["total_ms"] for a, b in zip(rows, controls, strict=True)
        ]
        table.append(
            {
                "case": case,
                "format": fmt,
                "cache": cache,
                "greedy_first": greedy,
                "repetitions": len(rows),
                "input_tokens": rows[0]["input_tokens"],
                "cached_tokens": rows[0]["cached_tokens"],
                "output_token_lengths_with_eog": dict(
                    Counter(len(r["output_tokens_with_eog"]) for r in rows)
                ),
                "correct": sum(row["correct"] for row in rows),
                "same_tokens_as_paired_control": sum(token_equal),
                "same_decisions_as_paired_control": sum(decision_equal),
                "greedy_proposal_acceptance": (
                    round(
                        sum(r["valid_greedy_proposals"] for r in rows)
                        / sum(len(r["output_tokens_with_eog"]) for r in rows),
                        4,
                    )
                    if greedy
                    else None
                ),
                "median_ms": {
                    metric: round(statistics.median(row[metric] for row in rows), 3)
                    for metric in metrics
                },
                "paired_total_ms_saved_median": round(statistics.median(wins), 3),
            }
        )
    return {
        "environment": meta,
        "snapshots": [r for r in events if r["event"] == "public_snapshot"],
        "measured_runs": len(samples),
        "table": table,
    }


if __name__ == "__main__":
    print(json.dumps(summarize(sys.argv[1]), ensure_ascii=False, indent=2))
