"""Verify the frozen 36-case CPU retrieval audit against saved actual Qwen input hashes.

Run from ai/ with PYTHONPATH=. and pass --ner-dir if the local NER is elsewhere.
"""

import argparse
import json
import tempfile
import uuid
from collections import Counter
from hashlib import sha256
from pathlib import Path

from privacy_memory.semantic import E5Embedder
from privmask.local import LocalStore
from privmask.ner import NERDetector
from privmask.retrieval import CandidateRetriever
from scripts.evaluate_diary_pipelines import FROZEN, GoldNames, evaluate_case, location

HERE = Path(__file__).resolve().parent


class CaptureBundle:
    identity = "audit-frozen-candidates-only"

    def __init__(self):
        self.mentions = {}

    def decide(self, bundle):
        self.mentions = {location(m): m for m in bundle["mentions"]}
        return {
            "decisions": [
                {
                    "mention_id": m["mention_id"],
                    "action": "unresolved",
                    "target": "",
                    "evidence": "",
                }
                for m in bundle["mentions"]
            ]
        }


class TopTenAudit(CandidateRetriever):
    def __init__(self, encoder):
        super().__init__(encoder, 5)
        self.extended = CandidateRetriever(encoder, 10)
        self.by_span = {}

    def search(self, store, scope, mention, context, session_id):
        normal = super().search(store, scope, mention, context, session_id)
        extended = self.extended.search(store, scope, mention, context, session_id)
        if normal["candidates"] != extended["candidates"][:5]:
            raise ValueError("candidate order or score changed with top_k")
        self.by_span[(mention.start, mention.end, mention.type)] = extended[
            "candidates"
        ]
        return normal


def replay_case(case, detector, encoder, expected_hash):
    retriever = TopTenAudit(encoder)
    capture = CaptureBundle()
    with tempfile.TemporaryDirectory() as tmp:
        store = LocalStore(str(Path(tmp) / "case.db"))
        try:
            row = evaluate_case(case, store, detector, retriever, capture)
        finally:
            store.close()
    if row["bundle_hash"] != expected_hash or row.get("error"):
        raise ValueError(
            f"replayed bundle differs from the actual Qwen input for {case['id']}"
        )
    ids = {
        uuid.uuid5(uuid.NAMESPACE_URL, f"diary-v1/{case['id']}/{e['key']}").hex: e[
            "key"
        ]
        for e in case["registry"]
    }
    totals = Counter()
    mentions = []
    for gold in case["mentions"]:
        target = gold["target"]
        if gold["type"] not in {"PERSON", "ORGANIZATION"}:
            totals["excluded_contacts"] += 1
            continue
        if target not in ids.values():
            totals["excluded_unresolvable" if target is None else "excluded_new"] += 1
            continue
        loc = location(gold)
        actual = capture.mentions.get(loc)
        totals["existing"] += 1
        totals[gold["source"]] += 1
        totals["exact_gold_span_in_bundle"] += int(actual is not None)
        candidate_keys = (
            [ids[c["entity_id"]] for c in retriever.by_span.get(loc, [])]
            if actual
            else []
        )
        rank = candidate_keys.index(target) + 1 if target in candidate_keys else None
        for k in (1, 3, 5, 10):
            totals[f"at_{k}"] += int(rank is not None and rank <= k)
        mentions.append(
            {
                "case": case["id"],
                "location": list(loc),
                "target": target,
                "rank": rank,
                "alias_overflow": bool(actual and actual["alias_overflow"]),
            }
        )
    return totals, mentions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--e5-dir", type=Path, default=Path("models/multilingual-e5-small-portable")
    )
    parser.add_argument("--ner-dir", type=Path, required=True)
    args = parser.parse_args()
    raw = (HERE / "blinded-diary-v1.json").read_bytes().replace(b"\r\n", b"\n")
    evidence = json.loads((HERE / "retrieval-recall-36.json").read_bytes())
    if sha256(raw).hexdigest() != FROZEN or evidence["suite_sha256"] != FROZEN:
        raise ValueError("suite evidence mismatch")
    encoder = E5Embedder(args.e5_dir, device="cpu", model_file="model.onnx")
    ner = NERDetector(args.ner_dir, quantized=True)
    if (encoder.identity, ner.identity) != (evidence["encoder"], evidence["ner"]):
        raise ValueError("model identity mismatch")
    for lane, saved in evidence["lanes"].items():
        totals = Counter()
        mentions = []
        for case in json.loads(raw):
            counts, case_mentions = replay_case(
                case,
                ner if lane == "ner" else GoldNames(case),
                encoder,
                saved["bundle_sha256_by_case"][case["id"]],
            )
            totals.update(counts)
            mentions.extend(case_mentions)
        expected = [
            {k: v for k, v in x.items() if k != "actual"} for x in saved["mentions"]
        ]
        if totals != saved["totals"] or mentions != expected:
            raise ValueError(f"candidate results differ from frozen evidence in {lane}")
        print(lane, json.dumps(dict(totals), sort_keys=True))


if __name__ == "__main__":
    main()
