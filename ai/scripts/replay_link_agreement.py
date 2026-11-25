"""Replay a conservative second opinion on independently recorded synthetic judgments.

A second judge is consulted only for an automatic document with
multiple identity mentions, a reference, or competing exact registered aliases.
It can veto the first decision but never approve a held document.
"""

import argparse
import json
from pathlib import Path

from privmask.linking import reference_surface
from privmask.retrieval import alias_key


def needs_review(plans, registry):
    identity = [p for p in plans if p["type"] in ("PERSON", "ORGANIZATION")]
    if len(identity) >= 2:
        return True
    for p in identity:
        name = alias_key(p["surface"])
        same_name = sum(
            r["type"] == p["type"]
            and name in {alias_key(n) for n in [r["canonical"], *r.get("aliases", [])]}
            for r in registry
        )
        if reference_surface(p["surface"]) or same_name > 1:
            return True
    return False


def assignment(row):
    # Stable registered IDs identify existing people. New groups are compared
    # through their issued tokens in the complete masked text. Synthetic cases
    # run in identical isolated initial registries with deterministic numbering.
    return (
        row["masked_text"],
        [
            (
                p["type"],
                p["start"],
                p["end"],
                p["action"],
                p["entity_id"] if p["action"] == "select_existing" else None,
            )
            for p in row["plans"]
        ],
    )


def score(cases, first, second):
    if [r["id"] for r in first] != [c["id"] for c in cases] or [
        r["id"] for r in second
    ] != [c["id"] for c in cases]:
        raise ValueError("unpaired or incomplete reports")
    reviews = accepted = wrong = extra_holds = leaks = 0
    for case, a, b in zip(cases, first, second):
        if "error" in a or "error" in b:
            raise ValueError("errored judge reports cannot establish policy parity")
        if not a["sent"]:
            continue
        if needs_review(a["plans"], case["registry"]):
            reviews += 1
            if not b["sent"] or assignment(a) != assignment(b):
                extra_holds += int(a["fully_resolvable"])
                continue
        accepted += 1
        wrong += int(not a["exact"])
        leaks += int(bool(a["exposed_spans"]))
    return {
        "cases": len(cases),
        "sent": accepted,
        "incorrect_sent": wrong,
        "sent_with_raw_leak": leaks,
        "second_judgments": reviews,
        "extra_unnecessary_holds": extra_holds,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--first-report", type=Path, required=True)
    parser.add_argument("--second-report", type=Path, required=True)
    parser.add_argument("--first", required=True)
    parser.add_argument("--second", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()

    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))

    summary = score(
        read(args.cases),
        read(args.first_report)[args.first],
        read(args.second_report)[args.second],
    )
    summary.update(first=args.first, second=args.second, measured_online=False)
    args.out.write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
