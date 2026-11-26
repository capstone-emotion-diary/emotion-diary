"""Build paired fixture-only requests, using the same short handles as Nano."""

import argparse
import hashlib
import json
import re
from pathlib import Path


def prepare(qwen_source, nano_source, dest):
    known = {
        f["case"]: f
        for f in json.loads(qwen_source.read_bytes())
        if f["format"] == "input"
    }
    nano = json.loads(nano_source.read_bytes())
    if len(nano) != len(known) or {r["case"] for r in nano} != set(known):
        raise ValueError("different fixture sets")
    paired = []
    for index, row in enumerate(nano):
        key = row["case"]
        fixture = known[key]
        if (
            fixture["system"] != row["system"]
            or fixture["prompt"] != row["full"]["prompt"]
        ):
            raise ValueError("system or candidate input changed")
        full = dict(fixture, case=f"full-{key}")
        staged = dict(fixture, case=f"staged-{key}")
        if "short" in row:
            raw = json.loads(fixture["prompt"])
            short = json.loads(row["short"]["prompt"])
            handles = {}
            for full_profile, short_profile in zip(
                raw["people"], short["people"], strict=True
            ):
                uid, handle = full_profile[0], short_profile[0]
                if not re.fullmatch(r"[0-9a-f]{32}", uid) or not re.fullmatch(
                    r"e[1-9][0-9]*", handle
                ):
                    raise ValueError("unexpected or invalid identity reference")
                if handle in handles or uid in handles.values():
                    raise ValueError("candidate reference collision")
                handles[handle] = uid
                full_profile[0] = handle
            if raw != short:
                raise ValueError("the short request changed data beyond candidate IDs")
            grammar = fixture["grammar"]
            for handle, uid in handles.items():
                grammar = grammar.replace(uid, handle)
            staged["short"] = {
                "prompt": row["short"]["prompt"],
                "grammar": grammar,
                "handles": handles,
            }
        paired.extend([full, staged] if index % 2 == 0 else [staged, full])
    data = json.dumps(paired, ensure_ascii=False, separators=(",", ":")).encode()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("qwen_source", "nano_source", "dest"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    print(prepare(args.qwen_source, args.nano_source, args.dest))
