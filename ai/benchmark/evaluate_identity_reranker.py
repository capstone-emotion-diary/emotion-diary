"""Evaluate a Korean retrieval cross-encoder on frozen, real identity candidates.

This diagnostic does not issue identities or send text. Existing/new/hold labels
are used only after ranking. Run with a local snapshot of KURE-Reranker-nano.
"""

import argparse
import hashlib
import json
import statistics
import time
import uuid
from collections import Counter
from pathlib import Path

import torch
import transformers
from transformers import AutoModelForSequenceClassification, AutoTokenizer

MODEL_REV = "ad02a90a6bb00811bc9bfe9fdf2f0fdb7f89ad64"
MODEL_SHA256 = "41e752090da96fcab4813a9ba82259c31c6d28453c18189322ae63d5599a30c0"
SUITE_SHA = "f9b4e71e9deaf99c4093349372cca3b2dc9cd8b32ecf91aeb02d9306127c147c"


def read(path):
    return json.loads(path.read_bytes())


def pairs_for(text, mention, profiles, quotes):
    start, end = mention["start"], mention["end"]
    assert text[start:end] == mention["surface"]
    query = text[:start] + "〈" + text[start:end] + "〉" + text[end:]
    kind = {"PERSON": "사람", "ORGANIZATION": "기관"}[mention["type"]]
    pairs = []
    for _, ref, context_ids, _, alias_match, _ in mention["candidates"]:
        entity_id, name, label, status, aliases = profiles[int(ref[1:]) - 1]
        doc = " ".join(
            [
                f"{kind} {name}.",
                label,
                " ".join(aliases),
                " ".join(quotes[i - 1] for i in context_ids),
            ]
        ).strip()
        pairs.append((entity_id, query, doc, alias_match, status))
    return pairs


def counts(rows):
    existing = [
        r for r in rows if r["gold_kind"] == "existing" and r["gold_in_candidates"]
    ]
    multi = [r for r in existing if r["candidate_count"] >= 2]
    return {
        "ranked_mentions": len(rows),
        "gold_kinds": dict(Counter(r["gold_kind"] for r in rows)),
        "existing_gold_in_candidates": len(existing),
        "existing_multiple_candidates": len(multi),
        **{
            group: {
                "n": len(items),
                "current_candidate_order_top1_correct": sum(
                    r["initial_correct"] for r in items
                ),
                "kure_top1_correct": sum(r["ranked_correct"] for r in items),
            }
            for group, items in [
                ("all_existing_in_list", existing),
                ("multiple_existing_in_list", multi),
            ]
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ["suite", "capture", "requests", "current", "model", "out"]:
        parser.add_argument("--" + flag, type=Path, required=True)
    args = parser.parse_args()
    with (args.model / "model.safetensors").open("rb") as weights:
        if hashlib.file_digest(weights, "sha256").hexdigest() != MODEL_SHA256:
            raise ValueError("expected the pinned KURE-Reranker-nano weights")
    if (
        hashlib.sha256(args.suite.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        != SUITE_SHA
    ):
        raise ValueError("expected the project's frozen 120 cases")
    cases = {v["id"]: v for v in read(args.suite)}
    current = read(args.current)["input"]
    captures = {r["case"]: r["bundle_hash"] for r in read(args.capture)["rows"]}
    requests = {r["case"]: json.loads(r["prompt"]) for r in read(args.requests)}
    if (
        len(cases) != 120
        or set(cases) != {r["id"] for r in current}
        or len(current) != 120
    ):
        raise ValueError("incomplete current baseline")
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    tokenizer = AutoTokenizer.from_pretrained(args.model, local_files_only=True)
    model = (
        AutoModelForSequenceClassification.from_pretrained(
            args.model, local_files_only=True, attn_implementation="eager"
        )
        .cpu()
        .eval()
    )

    def score(pairs):
        start = time.perf_counter()
        inputs = tokenizer(
            [p[1] for p in pairs],
            [p[2] for p in pairs],
            padding=True,
            truncation=True,
            max_length=512,
            return_tensors="pt",
        )
        with torch.inference_mode():
            scores = model(**inputs).logits.reshape(-1).tolist()
        return scores, round((time.perf_counter() - start) * 1000, 3)

    score(
        [
            (
                "warm",
                "오늘 만난 사람은 누구지?",
                "어릴 때부터 알던 친구.",
                False,
                "confirmed",
            )
        ]
    )
    rows, accepted, durations = [], [], []
    mentions_without_candidates = 0
    for record in current:
        if not record["judge_calls"]:
            continue
        cid = record["id"]
        if captures[cid] != record["bundle_hash"]:
            raise ValueError(f"candidate hash mismatch: {cid}")
        bundle, case = requests[cid], cases[cid]
        assert bundle["text"] == case["text"]
        gold = {(m["start"], m["end"], m["type"]): m for m in case["mentions"]}
        registry = {
            uuid.uuid5(uuid.NAMESPACE_URL, f"diary-v1/{cid}/{e['key']}").hex: e["key"]
            for e in case["registry"]
        }
        for m in bundle["mentions"]:
            pairs = pairs_for(case["text"], m, bundle["people"], bundle["quotes"])
            if not pairs:
                mentions_without_candidates += 1
                continue
            scores, ms = score(pairs)
            durations.append(ms)
            order = sorted(range(len(pairs)), key=lambda i: -scores[i])
            top = order[0]
            keys = [registry[p[0]] for p in pairs]
            target = gold.get((m["start"], m["end"], m["type"]))
            key = target["target"] if target else None
            kind = (
                "off_span"
                if target is None
                else "ambiguous"
                if key is None
                else "existing"
                if key in registry.values()
                else "new"
            )
            row = dict(
                case=cid,
                mention=m["mention_id"],
                candidate_count=len(keys),
                gold_kind=kind,
                gold_in_candidates=key in keys,
                initial_correct=key == keys[0],
                ranked_correct=key == keys[top],
                current_first=keys[0],
                kure_first=keys[top],
                gold=key,
                logits=scores,
                rerank_ms=ms,
            )
            rows.append(row)
            # Predeclared routing probe. A single candidate has no measured margin.
            # No thresholds are fitted on these 120 cases.
            if (
                len(bundle["mentions"]) == 1
                and len(order) >= 2
                and pairs[top][3]
                and pairs[top][4] == "confirmed"
                and scores[top] >= 0
                and scores[top] - scores[order[1]] >= 2
            ):
                accepted.append(row)
    ordered = sorted(durations)
    if not ordered:
        raise ValueError("no real candidate pairs")
    result = {
        "model": "nlpai-lab/KURE-Reranker-nano",
        "revision": MODEL_REV,
        "weights_sha256": MODEL_SHA256,
        "runtime": {
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "parameters": sum(p.numel() for p in model.parameters()),
            "threads": torch.get_num_threads(),
            "device": str(model.device),
        },
        "scope": "PC CPU only, 2 PyTorch threads, warmed single mention incl tokenization and all its candidate profiles. No Android or end-to-end send latency.",
        "cases": len(cases),
        "qwen_requests_in_current": sum(r["judge_calls"] for r in current),
        "mentions_without_candidates": mentions_without_candidates,
        "pairs": sum(r["candidate_count"] for r in rows),
        "ranked_requests": len({r["case"] for r in rows}),
        "ranking": counts(rows),
        "routing_probe_ids": [r["case"] for r in accepted],
        "routing_probe_wrong_ids": [
            r["case"] for r in accepted if not r["ranked_correct"]
        ],
        "timings_ms": {
            "p50": statistics.median(ordered),
            "p95": ordered[(95 * len(ordered) + 99) // 100 - 1],
        },
        "rows": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=True)
    )


if __name__ == "__main__":
    main()
