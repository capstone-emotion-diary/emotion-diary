"""Summarize voluntary free-dialogue reviews locally, without printing diary text."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median


def edit_distance(first, second):
    if first == second:
        return 0
    if len(first) < len(second):
        first, second = second, first
    row = list(range(len(second) + 1))
    for i, left in enumerate(first, 1):
        previous, row = row, [i]
        for j, right in enumerate(second, 1):
            row.append(
                min(previous[j] + 1, row[-1] + 1, previous[j - 1] + (left != right))
            )
    return row[-1]


def summarize(reviews):
    groups = defaultdict(list)
    outcomes = defaultdict(Counter)
    for review in reviews:
        condition = review["condition"]
        status = review.get("status", "reviewed")
        if status not in {"reviewed", "not_completed", "generation_failed"}:
            raise ValueError("Unknown review status")
        outcomes[condition][status] += 1
        if status != "reviewed":
            continue
        draft, edited = review["draft"], review["approved"]
        if not all(isinstance(s, str) and 0 < len(s) <= 20000 for s in (draft, edited)):
            raise ValueError(
                "Each review needs a draft and approved text of 1 to 20000 characters"
            )
        ease = review["ease_of_continuing"]
        corrections = review["factual_corrections"]
        if (
            type(ease) is not int
            or not 1 <= ease <= 5
            or type(corrections) is not int
            or corrections < 0
        ):
            raise ValueError("Invalid ease rating or factual correction count")
        groups[condition].append((edit_distance(draft, edited), ease, corrections))
    summary = {}
    for condition, counts in outcomes.items():
        rows = groups[condition]
        summary[condition] = {
            "sessions": counts.total(),
            "not_completed": counts["not_completed"],
            "generation_failed": counts["generation_failed"],
            "reviewed_diaries": len(rows),
            "approved_unchanged": sum(r[0] == 0 for r in rows),
            "median_character_edits": median(r[0] for r in rows) if rows else None,
            "median_ease_of_continuing": median(r[1] for r in rows) if rows else None,
            "diaries_requiring_fact_corrections": sum(r[2] > 0 for r in rows),
            "user_reported_fact_corrections": sum(r[2] for r in rows),
        }
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reviews", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            summarize(json.loads(args.reviews.read_text(encoding="utf-8"))),
            ensure_ascii=False,
            indent=2,
        )
    )
