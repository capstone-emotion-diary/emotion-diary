"""Collect synthetic GPU experiment reports without copying diary text or public examples."""

import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def selection_ranking(arms):
    baseline_auto = arms["blinded-v1"]["gold"]["legacy"]["auto"]
    floor = math.ceil(baseline_auto * 0.75)
    candidates = []
    for name, arm in arms.items():
        if name != "blinded-v1" and not name.startswith("arm-"):
            continue
        if (
            "gold" not in arm
            or arm["corpus_sha256"] != arms["blinded-v1"]["corpus_sha256"]
        ):
            continue
        for mode, v in arm["gold"].items():
            if v["errors"] == 0 and v["auto"] >= floor:
                candidates.append(
                    (
                        v["wrong_auto"],
                        -v["exact"],
                        v["unnecessary_holds"],
                        v["ready_ms"]["p50"],
                        name,
                        mode,
                    )
                )
    return {
        "minimum_sent": floor,
        "qualified_order": [
            {"arm": name, "format": mode}
            for _, _, _, _, name, mode in sorted(candidates)
        ],
    }


def resource_comparison(root, names):
    runs = []
    for name in names:
        source = root / name
        meta = load(source / "summary.json")
        rows = load(source / "cases-ner.json")["input"]
        runs.append((name, meta, {r["id"]: r for r in rows}))
    _, baseline, reference = runs[0]
    result = {}
    for name, meta, cases in runs:
        if list(reference) != list(cases) or any(
            meta[k] != baseline[k]
            for k in ("corpus_sha256", "weights_sha256", "frontend", "collision_review")
        ):
            raise ValueError(f"incompatible resource benchmark {name}")
        # Internal candidate UUIDs of newly created entities are request-local.
        signature = (
            "sent",
            "exact",
            "error",
            "answers",
            "issued_tokens",
            "exposed_spans",
            "restored_probe",
        )
        different = [
            cid
            for cid, row in cases.items()
            if any(row.get(k) != reference[cid].get(k) for k in signature)
        ]
        result[name] = {
            "cases": len(cases),
            "settings": meta["runtime_settings"],
            "changed_audit_outcomes_vs_reference": different,
            "ready_ms": meta["ner"]["input"]["ready_ms"],
            "sent": meta["ner"]["input"]["auto"],
            "wrong_sent": meta["ner"]["input"]["wrong_auto"],
            "exact": meta["ner"]["input"]["exact"],
        }
    return result


def summarize(root):
    result = {
        "device": "NVIDIA GeForce RTX 4070 SUPER",
        "end_to_end": {},
        "arms": {},
        "detectors": {},
        "agreement_replays": {},
        "raw_sha256": {},
    }
    raw_hashes = result["raw_sha256"]
    for path in sorted(root.rglob("summary.json")):
        v = load(path)
        if "corpus_sha256" not in v:
            continue
        arm = path.parent.name
        if arm in result["arms"]:
            raise ValueError(f"ambiguous result directory name: {arm}")
        offload = v["offload"]
        if (
            offload["offloaded_layers"] != offload["total_layers"]
            or "4070 SUPER" not in offload["device_log"]
        ):
            raise ValueError(f"GPU offload not verified in {arm}")
        entry = {
            k: v[k]
            for k in (
                "corpus_sha256",
                "weights_sha256",
                "initialization",
                "offload",
                "duty_percent",
                "command",
                "frontend",
                "collision_review",
                "resources",
                "runtime_settings",
                "model",
                "collision_policy_sha256",
                "judges",
            )
            if k in v
        }
        for lane in ("gold", "ner"):
            if lane not in v:
                continue
            raw = path.with_name("cases-" + lane + ".json")
            raw_hashes[raw.relative_to(root).as_posix()] = sha(raw)
            rows = load(raw)
            entry[lane] = {}
            for mode, metrics in v[lane].items():
                cases = rows[mode]
                if len(cases) != metrics["cases"] or len(
                    {r["id"] for r in cases}
                ) != len(cases):
                    raise ValueError(f"incomplete cases in {arm}/{lane}/{mode}")
                decision = sorted(
                    r["ready_ms"] if r["sent"] else r["held_ms"]
                    for r in cases
                    if "error" not in r
                )
                entry[lane][mode] = (
                    {
                        **metrics,
                        "decision_all_nonerror_ms": {
                            "p50": round(statistics.median(decision), 2),
                            "p95_nearest_rank": round(
                                decision[math.ceil(0.95 * len(decision)) - 1], 2
                            ),
                        },
                    }
                    if decision
                    else metrics
                )
        result["arms"][arm] = entry
        raw_hashes[path.relative_to(root).as_posix()] = sha(path)

    for path in sorted((root / "end-to-end").glob("*-duty100.json")):
        v = load(path)
        if v.get("status") != "completed":
            raise ValueError(f"incomplete {path}")
        profiles = v["profiles"]
        result["end_to_end"][v["configuration"]["wire_format"]] = {
            str(n): {
                "n": len(rows),
                "ready_ms": [round(r["ready_ms"], 2) for r in rows],
                "correct": sum(r["correct_links"] for r in rows),
                "restored": sum(r["echo_matches_input"] for r in rows),
            }
            for n in sorted({p["mention_count"] for p in profiles})
            if (rows := [p for p in profiles if p["mention_count"] == n])
        }
        raw_hashes[path.relative_to(root).as_posix()] = sha(path)
    for path in sorted(root.glob("frontend-*.json")):
        result["detectors"][path.stem] = load(path)
        raw_hashes[path.name] = sha(path)
    for path in sorted(root.glob("agreement-*.json")):
        result["agreement_replays"][path.stem] = load(path)
    raw = root / "prefix-grammar" / "summary.json"
    result["native_q4"] = load(raw)
    raw_hashes["prefix-grammar/raw.jsonl"] = sha(raw.with_name("raw.jsonl"))
    parity = root / "native-parity-120" / "policy-parity.json"
    if parity.exists():
        result["native_4b_confirmation"] = {
            k: v for k, v in load(parity).items() if k != "rows"
        }
        for name in ("native.jsonl", "requests.json", "policy-parity.json"):
            path = parity.with_name(name)
            raw_hashes[path.relative_to(root).as_posix()] = sha(path)
    raw = root / "retrieval-scaling" / "results.json"
    result["retrieval"] = [
        {
            "registry_size": g["registry_size"],
            "median": g["medians"],
            "samples": len(g["samples"]),
            "max_score_difference": max(
                x["max_score_difference"] for x in g["samples"]
            ),
        }
        for g in load(raw)["groups"]
    ]
    raw_hashes["retrieval-scaling/results.json"] = sha(raw)
    if "blinded-v1" in result["arms"]:
        result["selection"] = selection_ranking(result["arms"])
    resources = ("resource-q065-t1-b32", "resource-q2-t2-b32", "resource-q2-t2-b256")
    if all(name in result["arms"] for name in resources):
        result["resource_comparison_24"] = resource_comparison(root, resources)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.write_text(
        json.dumps(summarize(args.runs), indent=2, ensure_ascii=False), encoding="utf-8"
    )
