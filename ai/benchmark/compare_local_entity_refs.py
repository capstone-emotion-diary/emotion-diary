"""Paired RTX study of short request-local entity references in the full JSON contract.

Run from ai/ with python -m benchmark.compare_local_entity_refs --help.
Both arms use early collision review, serial greedy constrained decoding, identical
public prompt cache and real file-backed finalization. No model endpoint is contacted.
"""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from benchmark.compare_masking_paths import (
    FIXTURES,
    MODEL_SHA,
    SUITE,
    digest,
    measure,
    quality,
    timing,
)
from benchmark.confirmation_sampler_parity import policy_outcomes
from privacy_memory.semantic import E5Embedder
from privmask.detectors import build_detector
from privmask.linking import LocalLinkJudge
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever
from scripts.compare_detector_judges import time_to_disposition
from scripts.evaluate_diary_pipelines import SUITES, summarize


def short_bundle(bundle):
    pointers = {}
    mentions = []
    for mention in bundle["mentions"]:
        candidates = []
        for candidate in mention["candidates"]:
            entity_id = candidate["entity_id"]
            if entity_id not in pointers:
                pointers[entity_id] = "e" + str(len(pointers) + 1)
            candidates.append(dict(candidate, entity_id=pointers[entity_id]))
        mentions.append(dict(mention, candidates=candidates))
    return dict(bundle, mentions=mentions), {v: k for k, v in pointers.items()}


class BenchJudge(LocalLinkJudge):
    def __init__(self, shortened):
        super().__init__(wire_format="input")
        self.shortened = shortened
        self.last_output = None

    def decide(self, bundle):
        if self.shortened:
            wire_bundle, lookup = short_bundle(bundle)
            result = super().decide(wire_bundle)
            for decision in result["decisions"]:
                if decision["action"] == "link_existing":
                    if decision["target"] not in lookup:
                        raise PrivacyError(
                            "link_target_not_in_candidates", stage="identity"
                        )
                    decision["target"] = lookup[decision["target"]]
        else:
            result = super().decide(bundle)
        # The caller's original per-mention allowlist and evidence checks still run.
        self.last_output = result
        return result


def summarize_pairs(rows):
    pairs = [(lanes["baseline"], lanes["short"]) for lanes in rows.values()]
    called = [(a, b) for a, b in pairs if a["judge_calls"] and b["judge_calls"]]
    sent = [(a, b) for a, b in pairs if a["sent"] and b["sent"]]
    held = [(a, b) for a, b in pairs if a.get("held") and b.get("held")]
    same_decisions = [
        (a, b)
        for a, b in called
        if a["domain_decisions_sha256"] == b["domain_decisions_sha256"]
    ]
    outcome = {}
    for arm in ("baseline", "short"):
        arm_rows = [lanes[arm] for lanes in rows.values()]
        outcome[arm] = {
            "quality": quality(arm_rows),
            "metrics": summarize(arm_rows),
            "total_input_tokens": sum(
                r["native"].get("input_tokens", 0) for r in arm_rows
            ),
            "total_dynamic_tokens": sum(
                r["native"].get("input_tokens", 0) - r["native"].get("cached_tokens", 0)
                for r in arm_rows
            ),
            "total_decode_calls": sum(
                r["native"].get("decode_calls", 0) for r in arm_rows
            ),
            "public_prefix_lengths": sorted(
                {
                    r["native"].get("cached_tokens", 0)
                    for r in arm_rows
                    if r["judge_calls"]
                }
            ),
        }
    mismatch = {
        "detector": [
            a["id"] for a, b in pairs if a["detector_spans"] != b["detector_spans"]
        ],
        "input_bundle": [
            a["id"] for a, b in pairs if a["bundle_hash"] != b["bundle_hash"]
        ],
        "judge_calls": [
            a["id"] for a, b in pairs if a["judge_calls"] != b["judge_calls"]
        ],
        "policy": [
            a["id"] for a, b in pairs if policy_outcomes(a) != policy_outcomes(b)
        ],
        "decoded_decisions": [
            a["id"]
            for a, b in called
            if a["domain_decisions_sha256"] != b["domain_decisions_sha256"]
        ],
        "joint_hold_pending": [
            a["id"] for a, b in held if a["pending_sha256"] != b["pending_sha256"]
        ],
        "new_correct_auto": [
            a["id"]
            for a, b in pairs
            if b["sent"] and b["exact"] and not (a["sent"] and a["exact"])
        ],
        "lost_correct_auto": [
            a["id"]
            for a, b in pairs
            if a["sent"] and a["exact"] and not (b["sent"] and b["exact"])
        ],
        "new_wrong_auto": [
            a["id"]
            for a, b in pairs
            if b["sent"] and not b["exact"] and not (a["sent"] and not a["exact"])
        ],
        "lost_wrong_auto": [
            a["id"]
            for a, b in pairs
            if a["sent"] and not a["exact"] and not (b["sent"] and not b["exact"])
        ],
        "new_hold": [a["id"] for a, b in pairs if b.get("held") and not a.get("held")],
        "lost_hold": [a["id"] for a, b in pairs if a.get("held") and not b.get("held")],
    }
    if any(mismatch[k] for k in ("detector", "input_bundle", "judge_calls")):
        raise ValueError("upstream mismatch on paired cases")
    return {
        "arms": outcome,
        "different_case_ids": mismatch,
        "paired_time": {
            "all_dispositions": timing(
                [(time_to_disposition(a), time_to_disposition(b)) for a, b in pairs]
            ),
            "both_called_dispositions": timing(
                [(time_to_disposition(a), time_to_disposition(b)) for a, b in called]
            ),
            "both_called_same_decisions": timing(
                [
                    (time_to_disposition(a), time_to_disposition(b))
                    for a, b in same_decisions
                ]
            ),
            "both_sent": timing([(a["ready_ms"], b["ready_ms"]) for a, b in sent]),
            "both_called_and_sent": timing(
                [
                    (a["ready_ms"], b["ready_ms"])
                    for a, b in sent
                    if a["judge_calls"] and b["judge_calls"]
                ]
            ),
            "both_held": timing([(a["held_ms"], b["held_ms"]) for a, b in held]),
            **{
                field: timing(
                    [(a["native"][field], b["native"][field]) for a, b in called]
                )
                for field in (
                    "prefill_ms",
                    "first_token_ms",
                    "decode_ms",
                    "sample_ms",
                    "total_ms",
                )
            },
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("worker", "backend-dir", "gguf", "ner-dir", "e5-dir", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    source = SUITE.read_bytes().replace(b"\r\n", b"\n")
    cases = json.loads(source)
    suite_hash = hashlib.sha256(source).hexdigest()
    if (
        SUITES[SUITE.name] != (suite_hash, len(cases))
        or len({c["id"] for c in cases}) != 120
    ):
        raise ValueError("unexpected confirmation suite")
    with args.gguf.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != MODEL_SHA:
            raise ValueError("unexpected Qwen3 weights")
    args.out.mkdir(parents=True, exist_ok=True)
    detector = build_detector("combined", ner_directory=args.ner_dir)
    retriever = CandidateRetriever(E5Embedder(args.e5_dir, model_file="model.onnx"), 5)
    judges = {name: BenchJudge(name == "short") for name in ("baseline", "short")}
    command = [
        str(args.worker),
        str(args.backend_dir),
        str(args.gguf),
        "-",
        "-",
        "--stdio",
    ]
    rows = {}
    with (
        (args.out / "engine.log").open("x") as log,
        (args.out / "rows.jsonl").open("x", encoding="utf-8") as raw,
    ):
        with subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            text=True,
            encoding="utf-8",
        ) as worker:
            try:
                environment = json.loads(worker.stdout.readline())
                if (
                    "4070 SUPER" not in environment["device"]
                    or environment["gpu_model_bytes"] <= 0
                ):
                    raise ValueError("expected RTX 4070 SUPER offload")
                warm = json.loads(
                    (FIXTURES / "native-timing-requests.json").read_bytes()
                )
                sample = next(
                    r for r in warm if r["case"] == "one" and r["format"] == "input"
                )
                for _ in range(2):
                    worker.stdin.write(
                        json.dumps(dict(sample, forced=False, cache=True)) + "\n"
                    )
                    worker.stdin.flush()
                    reply = json.loads(worker.stdout.readline())
                    if not reply.get("correct") or not reply.get("public_tokens"):
                        raise ValueError("validated warmup failed")
                for index, case in enumerate(cases):
                    rows[case["id"]] = {}
                    for arm in (
                        ("baseline", "short")
                        if index % 2 == 0
                        else ("short", "baseline")
                    ):
                        judge = judges[arm]
                        judge.last_output = None
                        row = measure(
                            case, "early", worker, detector, retriever, judge, True
                        )
                        row.update(
                            arm=arm,
                            domain_decisions_sha256=digest(judge.last_output)
                            if judge.last_output is not None
                            else None,
                        )
                        if row["judge_calls"] and (
                            judge.last_output is None
                            or not row["native"].get("cached_tokens")
                        ):
                            raise ValueError("incomplete serial/cached inference")
                        rows[case["id"]][arm] = row
                        raw.write(json.dumps(row, ensure_ascii=False) + "\n")
                        raw.flush()
                    if (index + 1) % 10 == 0:
                        print(f"{index + 1}/{len(cases)} pairs", flush=True)
            finally:
                worker.stdin.close()
                if worker.wait(timeout=30):
                    raise RuntimeError("worker did not close cleanly")
    report = {
        "design": "Alternating order per case, 120 independent per-arm file-backed SQLite cases, same early hold, same serial decoder and public-only prefix. Carrier IDs only are changed and validated before local finalization. One observation per case and arm.",
        "environment": environment,
        "suite_sha256": suite_hash,
        "model_sha256": MODEL_SHA,
        "rows_sha256": hashlib.sha256(
            (args.out / "rows.jsonl").read_bytes()
        ).hexdigest(),
        "detector": detector.identity,
        **summarize_pairs(rows),
    }
    (args.out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
