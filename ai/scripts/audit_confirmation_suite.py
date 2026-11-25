"""Audit a synthetic held-out diary corpus without running the masking pipeline."""

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path


def normalized(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).casefold())


def structural_text(case):
    text = case["text"]
    for span in reversed(case["mentions"]):
        text = text[: span["start"]] + "[" + span["type"] + "]" + text[span["end"] :]
    return normalized(text)


def audit(cases, previous):
    ids, texts, frames = set(), set(), set()
    earlier_names = {
        normalized(name)
        for c in previous
        for name in (
            [e["canonical"] for e in c["registry"]] + list(c["new_canonicals"].values())
        )
    }
    for case in previous:
        ids.add(case["id"])
        texts.add(normalized(case["text"]))
        frames.add(structural_text(case))
    stats = Counter()
    counts, types, families = Counter(), Counter(), Counter()
    for case in cases:
        cid, text, mentions = case["id"], case["text"], case["mentions"]
        frame = structural_text(case)
        if cid in ids or normalized(text) in texts or frame in frames:
            raise ValueError(f"{cid}: duplicate ID, diary, or delexicalized diary")
        ids.add(cid)
        texts.add(normalized(text))
        frames.add(frame)
        known = {e["key"]: e["type"] for e in case["registry"]}
        created = case["new_canonicals"]
        names = [e["canonical"] for e in case["registry"]] + list(created.values())
        if earlier_names.intersection(normalized(n) for n in names):
            raise ValueError(
                f"{cid}: a canonical name is shared with the earlier suites"
            )
        if len(known) != len(case["registry"]) or set(known) & set(created):
            raise ValueError(f"{cid}: conflicting entity keys")
        seen_new = {}
        end = 0
        for m in mentions:
            start, stop = m["start"], m["end"]
            tag, target = m["type"], m["target"]
            if (
                not (end <= start < stop <= len(text))
                or text[start:stop] != m["surface"]
            ):
                raise ValueError(f"{cid}: invalid Unicode offsets for {m}")
            end = stop
            if tag not in {"PERSON", "ORGANIZATION", "PHONE", "EMAIL"}:
                raise ValueError(f"{cid}: unknown type {tag}")
            if m["source"] not in {"reference", "contact", "name"}:
                raise ValueError(f"{cid}: unknown mention source")
            if target is not None:
                if target in created:
                    if seen_new.setdefault(target, tag) != tag or not created[target]:
                        raise ValueError(f"{cid}: inconsistent new identity {target}")
                elif known.get(target) != tag:
                    raise ValueError(f"{cid}: unknown or inconsistent target {target}")
            types[tag] += 1
        if set(created) != set(seen_new):
            raise ValueError(f"{cid}: unused new identities")
        counts[len(mentions)] += 1
        families[case["family"]] += 1
        stats["cases_with_existing_target"] += any(
            m["target"] in known for m in mentions
        )
        stats["cases_with_new_target"] += bool(created)
        stats["must_hold"] += any(m["target"] is None for m in mentions)
        stats["cases_with_reference"] += any(
            m["source"] == "reference" for m in mentions
        )
        stats["cases_with_contact"] += any(m["source"] == "contact" for m in mentions)
    return {
        "cases": len(cases),
        "previous_cases_checked": len(previous),
        **stats,
        "mention_count": sum(types.values()),
        "mentions_by_type": dict(types),
        "diaries_by_mention_count": dict(sorted(counts.items())),
        "families": dict(sorted(families.items())),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", type=Path)
    parser.add_argument("--previous", nargs="+", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = args.suite.read_bytes().replace(b"\r\n", b"\n")
    previous = [c for p in args.previous for c in json.loads(p.read_bytes())]
    report = audit(json.loads(data), previous)
    report["sha256"] = hashlib.sha256(data).hexdigest()
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
