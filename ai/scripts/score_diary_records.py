"""Audit saved plans, issued tokens and canonical restoration without re-running a model."""

import argparse
import hashlib
import json
import uuid
from collections import Counter
from pathlib import Path

from privmask.cli import output
from privmask.detection import normalize
from privmask.protocol import PREFIX, TOKEN
from scripts.evaluate_diary_pipelines import (
    MODES,
    SUITES,
    choose,
    location,
    pareto,
    score_assignments,
    summarize,
)


def contact_key(kind, surface):
    # Plans already contain detector-accepted spans. Both frontends compare
    # phone numbers after removing separators, including dotted and landline
    # forms accepted by the combined frontend. Preserve any country prefix.
    if kind == "PHONE":
        digits = surface.translate(str.maketrans("", "", " .-"))
        if not digits.isascii() or not digits.removeprefix("+").isdigit():
            raise ValueError("unrecognized phone in saved evidence")
        return digits
    return normalize(kind, surface)


def rescore(case, row):
    if "error" in row and not row["sent"]:
        return row
    id_keys = {}
    token_keys = {}
    ordinals = Counter()
    seen_contacts = set()
    for entity in case["registry"]:
        typ = entity["type"]
        if typ in ("PHONE", "EMAIL"):
            key = (typ, contact_key(typ, entity["canonical"]))
            if key in seen_contacts:
                raise ValueError("duplicate normalized contact in registry")
            seen_contacts.add(key)
        ordinals[typ] += 1
        token_keys[f"[{PREFIX[typ]}_{ordinals[typ]:03d}]"] = entity["key"]
        id_keys[
            uuid.uuid5(uuid.NAMESPACE_URL, f"diary-v1/{case['id']}/{entity['key']}").hex
        ] = entity["key"]
    plans = row["plans"]
    predictions = {}
    if row["sent"]:
        tokens = [m.group() for m in TOKEN.finditer(row["masked_text"])]
        if len(plans) != len(tokens):
            raise ValueError("number of issued tokens differs from prepared mentions")
        intervals = []
        covered = bytearray(len(case["text"]))
        previous_end = 0
        for p, token in zip(plans, tokens):
            start, end = p["start"], p["end"]
            if not previous_end <= start < end <= len(covered):
                raise ValueError("invalid or overlapping issued token interval")
            if p["surface"] != case["text"][start:end]:
                raise ValueError("saved span differs from the input")
            if not token.startswith(f"[{PREFIX[p['type']]}_"):
                raise ValueError("issued token type differs from saved plan")
            previous_end = end
            covered[start:end] = b"\x01" * (end - start)
            predictions[location(p)] = (
                "registered/" + token_keys[token]
                if token in token_keys
                else "new/" + token
            )
            intervals.append((p["start"], p["end"], token))
        unprotected = [
            m["surface"]
            for m in case["mentions"]
            if m["source"] != "reference" and 0 in covered[m["start"] : m["end"]]
        ]
        if row["exposed_spans"] != unprotected:
            raise ValueError(
                "protected span exposure disagrees with the issued payload"
            )
        # Independently reconstruct the exact wire text from original Unicode spans and issued tokens.
        masked = case["text"]
        for start, end, token in reversed(intervals):
            masked = masked[:start] + token + masked[end:]
        if masked != row["masked_text"]:
            raise ValueError(
                "serialized payload does not match the issued token intervals"
            )
        row = {**row, "issued_tokens": tokens}
        if row.get("comparable_restore"):
            canonical = {
                **case["new_canonicals"],
                **{e["key"]: e["canonical"] for e in case["registry"]},
            }
            restore_gold = " / ".join(canonical[m["target"]] for m in case["mentions"])
            restored_ok = (
                set(predictions) == {location(m) for m in case["mentions"]}
                and row["restored_probe"] == restore_gold
            )
            if row["gold_restore_ok"] != restored_ok:
                raise ValueError("restoration check disagrees")
    else:
        saved = {
            location(m): answer for m, answer in zip(case["mentions"], row["answers"])
        }
        for p in plans:
            if p["action"] == "select_existing":
                answer = "registered/" + id_keys[p["entity_id"]]
            elif p["action"] == "create_new":
                answer = (
                    "new/" + contact_key(p["type"], p["surface"])
                    if p["type"] in ("EMAIL", "PHONE")
                    else saved.get(location(p), "new/unexpected-span")
                )
            else:
                answer = None
            predictions[location(p)] = answer
    scores = score_assignments(case["mentions"], case["new_canonicals"], predictions)
    if "error" in row:
        scores["exact"] = False
    return {**row, **scores}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    raw = args.suite.read_bytes().replace(b"\r\n", b"\n")
    digest, n = SUITES[args.suite.name]
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("unrecognized suite digest")
    cases = {c["id"]: c for c in json.loads(raw)}
    if len(cases) != n:
        raise ValueError("incomplete evaluation corpus")
    meta = json.loads((args.run_dir / "summary.json").read_bytes())
    if meta["corpus_sha256"] != digest:
        raise ValueError("source report references another suite")
    artifact = {
        k: meta[k]
        for k in (
            "corpus_sha256",
            "weights_sha256",
            "offload",
            "command",
            "initialization",
            "judges",
            "encoder",
            "duty_percent",
        )
    }
    artifact.update(
        {
            k: meta[k]
            for k in (
                "model",
                "runtime_settings",
                "frontend",
                "ner_identity",
                "collision_review",
                "collision_policy_sha256",
            )
            if k in meta
        }
    )
    artifact.update(corpus=args.suite.stem, raw_sha256={}, rows={}, changes={})
    for lane in ("gold", "ner"):
        records_path = args.run_dir / f"cases-{lane}.json"
        if lane not in meta:
            continue
        raw_rows = records_path.read_bytes()
        artifact["raw_sha256"][lane] = hashlib.sha256(raw_rows).hexdigest()
        records = json.loads(raw_rows)
        audited = {}
        changes = {}
        for m, rows in records.items():
            if len(rows) != n or set(r["id"] for r in rows) != set(cases):
                raise ValueError("incomplete run")
            audited[m] = [rescore(cases[r["id"]], r) for r in rows]
            changes[m] = [
                a["id"]
                for a, b in zip(rows, audited[m])
                if any(
                    a.get(k) != b.get(k)
                    for k in (
                        "exact",
                        "wrong_registered_id",
                        "false_merge",
                        "false_split",
                        "gold_restore_ok",
                    )
                )
            ]
        artifact[lane] = {m: summarize(rows) for m, rows in audited.items()}
        artifact[lane + "_pareto"] = pareto(artifact[lane])
        if lane == "gold" and set(audited) == set(MODES):
            artifact["gold_winner"] = choose(artifact[lane])
        artifact["changes"][lane] = changes
        fields = (
            "id",
            "exact",
            "sent",
            "error",
            "collision_review",
            "answers",
            "issued_tokens",
            "wrong_registered_id",
            "false_merge",
            "false_split",
            "exposed_spans",
            "comparable_restore",
            "gold_restore_ok",
            "roundtrip_ok",
            "judge_calls",
            "prepare_ms",
            "finalize_ms",
            "ready_ms",
            "held_ms",
            "judge_ms",
            "restore_ms",
            "total_ms",
        )
        artifact["rows"][lane] = {
            m: [{k: r[k] for k in fields if k in r} for r in rows]
            for m, rows in audited.items()
        }
    output(artifact, args.out)


if __name__ == "__main__":
    main()
