"""Produce gold-free, candidate-preserving snapshots for the Android judge benchmark."""

import argparse
import hashlib
import json
from pathlib import Path


def prepare(source, dest):
    fixtures = []
    for r in json.loads(source.read_bytes()):
        if r["format"] != "input":
            continue
        bundle = json.loads(r["prompt"])
        row = {
            "case": r["case"],
            "system": r["system"],
            "full": {"prompt": r["prompt"]},
        }
        handles = {}
        for m in bundle["mentions"]:
            for c in m["candidates"]:
                real = bundle["people"][int(c[1][1:]) - 1][0]
                handles.setdefault(real, f"e{len(handles) + 1}")
        if handles:
            for p in bundle["people"]:
                p[0] = handles[p[0]]
            short = json.dumps(
                bundle, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
            row["short"] = {"prompt": short.replace("<", "\\u003c")}
        fixtures.append(row)
    if not fixtures or len({r["case"] for r in fixtures}) != len(fixtures):
        raise ValueError("expected unique input-format fixtures")
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(fixtures, ensure_ascii=False, separators=(",", ":")).encode()
    dest.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    print(prepare(args.source, args.dest))
