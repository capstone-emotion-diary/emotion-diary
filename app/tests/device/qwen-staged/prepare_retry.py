"""Derive the two ambiguous holdout cases from the existing synthetic corpus."""

import argparse
import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "ai"))
from privmask.link_wire import encode


def prepare(source, dest):
    tests = []
    for item in json.loads(gzip.decompress(source.read_bytes())):
        case, bundle = item["case"], item["bundle"]
        if case["id"] not in {"blind24-16", "blind24-24"}:
            continue
        system, prompt, grammar = encode(bundle, "input")
        actions, targets, entity_ids = [], [], []
        if len(case["mentions"]) != len(bundle["mentions"]):
            raise ValueError("unmatched detection")
        for mention, gold in zip(bundle["mentions"], case["mentions"], strict=True):
            if (mention["start"], mention["end"]) != (gold["start"], gold["end"]):
                raise ValueError("mismatched span")
            entity_id = None
            if gold["target"] is not None:
                reg = next(r for r in case["registry"] if r["key"] == gold["target"])
                (entity_id,) = [
                    c["entity_id"]
                    for c in mention["candidates"]
                    if c["canonical"] == reg["canonical"] and c["label"] == reg["label"]
                ]
            actions.append("link_existing" if entity_id else "unresolved")
            targets.append(entity_id or "")
            entity_ids.append(entity_id)
        tests.append(
            {
                "case": case["id"],
                "format": "input",
                "system": system,
                "prompt": prompt,
                "grammar": grammar,
                "mentionIds": [m["mention_id"] for m in bundle["mentions"]],
                "expectedTargets": targets,
                "expectedActions": actions,
                "expectedEntityIds": entity_ids,
            }
        )
    if len(tests) != 2:
        raise ValueError("missing ambiguous fixtures")
    dest.write_text(
        json.dumps(tests, ensure_ascii=False, separators=(",", ":")), "utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    prepare(args.source, args.dest)
