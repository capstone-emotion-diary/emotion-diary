"""Measure post-hoc unresolved/invalid short-ID retry against original serial Qwen."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from benchmark.compare_local_entity_refs import BenchJudge
from benchmark.compare_masking_paths import (
    FIXTURES,
    MODEL_SHA,
    SUITE,
    digest,
    quality,
    timing,
)
from benchmark.confirmation_sampler_parity import encoded_request, policy_outcomes
from privacy_memory.semantic import E5Embedder
from privmask.detection import Mention
from privmask.detectors import build_detector
from privmask.linking import ContextResolver, LocalLinkJudge
from privmask.local import LocalStore
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever
from scripts.compare_detector_judges import time_to_disposition
from scripts.evaluate_diary_pipelines import SUITES, evaluate_case, summarize
from scripts.score_diary_records import rescore


class StagedJudge(LocalLinkJudge):
    def __init__(self, staged):
        super().__init__(wire_format="input")
        self.staged = staged
        self.short_judge = BenchJudge(True)
        self.route = "no_judge"
        self.answer = None

    def decide(self, bundle):
        if self.staged and any(m["candidates"] for m in bundle["mentions"]):
            self.route = "short"
            try:
                first = self.short_judge.decide(bundle)
                mentions = [Mention.from_dict(m) for m in bundle["mentions"]]
                ContextResolver._validate(
                    first,
                    mentions,
                    {m["mention_id"]: m for m in bundle["mentions"]},
                    bundle["text"],
                )
            except (KeyError, TypeError, AttributeError):
                self.route = "short_invalid_then_original"
            except PrivacyError as error:
                invalid = (
                    error.code.startswith("invalid_link")
                    or error.code.startswith("link_target_")
                    or error.code
                    in {
                        "invalid_new_link_target",
                        "model_output_truncated",
                        "model_output_empty",
                        "invalid_model_response",
                    }
                )
                if not invalid:
                    raise
                self.route = "short_invalid_then_original"
            else:
                if all(d["action"] != "unresolved" for d in first["decisions"]):
                    self.answer = first
                    return first
                self.route = "short_unresolved_then_original"
        else:
            self.route = "original_no_candidates" if self.staged else "original"
        self.answer = super().decide(bundle)
        return self.answer


def measure(case, staged, worker, detector, retriever):
    judge = StagedJudge(staged)
    traces = []

    def infer(url, body, api_key=None, **options):
        if (
            api_key is not None
            or not options.get("local_only")
            or len(traces) >= (2 if staged else 1)
        ):
            raise ValueError("unexpected transport or stage count")
        request = dict(encoded_request(case, "input", body), forced=False, cache=True)
        worker.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
        worker.stdin.flush()
        reply = json.loads(worker.stdout.readline())
        if "error" in reply:
            traces.append(dict(stage=judge.route, error=reply["error"]))
            if reply["error"] == "identity_output_truncated":
                raise PrivacyError("model_output_truncated")
            raise PrivacyError("native_inference_failed", stage="identity")
        if (
            reply["case"] != case["id"]
            or reply["forced"]
            or reply["public_tokens"] != 768
            or reply["cached_tokens"] not in (0, 768)
        ):
            raise ValueError("unexpected inference contract")
        traces.append(
            {
                k: v
                for k, v in reply.items()
                if k not in ("response", "output_tokens_with_eog")
            }
        )
        traces[-1].update(
            stage=judge.route, tokens_sha256=digest(reply["output_tokens_with_eog"])
        )
        return {
            "choices": [
                {"finish_reason": "stop", "message": {"content": reply["response"]}}
            ]
        }

    with tempfile.TemporaryDirectory() as tmp:
        store = LocalStore(str(Path(tmp) / "case.sqlite3"))
        try:
            with patch("privmask.transport.post_json", new=infer):
                row = evaluate_case(
                    case,
                    store,
                    detector,
                    retriever,
                    judge,
                    collision_review=True,
                    early_collision_review=True,
                )
        finally:
            store.close()
    if policy_outcomes(rescore(case, row)) != policy_outcomes(row):
        raise ValueError("issued-token rescore failed")
    return dict(
        row,
        arm="staged" if staged else "baseline",
        native=traces,
        route=judge.route,
        domain_decisions_sha256=digest(judge.answer)
        if judge.answer is not None
        else None,
    )


def report(rows):
    pairs = [(v["baseline"], v["staged"]) for v in rows.values()]
    inside = [(a, b) for a, b in pairs if a["judge_calls"] and b["judge_calls"]]
    if any(
        a["bundle_hash"] != b["bundle_hash"]
        or a["detector_spans"] != b["detector_spans"]
        or a["judge_calls"] != b["judge_calls"]
        for a, b in pairs
    ):
        raise ValueError("upstream changed")
    return {
        "metrics": {
            arm: summarize([v[arm] for v in rows.values()])
            for arm in ("baseline", "staged")
        },
        "quality": {
            arm: quality([v[arm] for v in rows.values()])
            for arm in ("baseline", "staged")
        },
        "physical_calls": {
            arm: sum(len(v[arm]["native"]) for v in rows.values())
            for arm in ("baseline", "staged")
        },
        "decode_calls": {
            arm: sum(
                n["decode_calls"]
                for v in rows.values()
                for n in v[arm]["native"]
                if "decode_calls" in n
            )
            for arm in ("baseline", "staged")
        },
        "failed_native_stages": {
            arm: [
                v[arm]["id"]
                for v in rows.values()
                if any("error" in n for n in v[arm]["native"])
            ]
            for arm in ("baseline", "staged")
        },
        "routes": dict(Counter(b["route"] for _, b in pairs)),
        "different_policy_ids": [
            a["id"] for a, b in pairs if policy_outcomes(a) != policy_outcomes(b)
        ],
        "different_pending_ids": [
            a["id"]
            for a, b in pairs
            if a.get("pending_sha256") != b.get("pending_sha256")
        ],
        "different_wire_or_issued_ids": [
            a["id"]
            for a, b in pairs
            if (a.get("masked_text"), a.get("issued_tokens"))
            != (b.get("masked_text"), b.get("issued_tokens"))
        ],
        "different_domain_decision_ids": [
            a["id"]
            for a, b in inside
            if a["domain_decisions_sha256"] != b["domain_decisions_sha256"]
        ],
        "paired_time": {
            "all": timing(
                [(time_to_disposition(a), time_to_disposition(b)) for a, b in pairs]
            ),
            "both_called": timing(
                [(time_to_disposition(a), time_to_disposition(b)) for a, b in inside]
            ),
            "both_sent": timing(
                [
                    (a["ready_ms"], b["ready_ms"])
                    for a, b in pairs
                    if a["sent"] and b["sent"]
                ]
            ),
            "both_called_sent": timing(
                [
                    (a["ready_ms"], b["ready_ms"])
                    for a, b in inside
                    if a["sent"] and b["sent"]
                ]
            ),
            "both_held": timing(
                [
                    (a["held_ms"], b["held_ms"])
                    for a, b in pairs
                    if a.get("held") and b.get("held")
                ]
            ),
            "both_called_held": timing(
                [
                    (a["held_ms"], b["held_ms"])
                    for a, b in inside
                    if a.get("held") and b.get("held")
                ]
            ),
            "retried": timing(
                [
                    (time_to_disposition(a), time_to_disposition(b))
                    for a, b in inside
                    if len(b["native"]) == 2
                ]
            ),
            **{
                field: timing(
                    [
                        (
                            sum(n[field] for n in a["native"]),
                            sum(n[field] for n in b["native"]),
                        )
                        for a, b in inside
                        if all(field in n for n in a["native"] + b["native"])
                    ]
                )
                for field in ("prefill_ms", "decode_ms", "total_ms")
            },
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("worker", "backend-dir", "gguf", "ner-dir", "e5-dir", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--suite", type=Path, default=SUITE)
    parser.add_argument("--suite-sha256")
    parser.add_argument("--suite-count", type=int)
    args = parser.parse_args()
    text = args.suite.read_bytes().replace(b"\r\n", b"\n")
    cases = json.loads(text)
    suite_hash = hashlib.sha256(text).hexdigest()
    expected = (
        SUITES[SUITE.name]
        if args.suite.resolve() == SUITE.resolve()
        else (args.suite_sha256, args.suite_count)
    )
    if (
        expected != (suite_hash, len(cases))
        or not cases
        or len({c["id"] for c in cases}) != len(cases)
    ):
        raise ValueError("unexpected frozen case suite")
    with args.gguf.open("rb") as fp:
        if hashlib.file_digest(fp, "sha256").hexdigest() != MODEL_SHA:
            raise ValueError("unexpected model")
    args.out.mkdir(parents=True, exist_ok=True)
    detector = build_detector("combined", ner_directory=args.ner_dir)
    retriever = CandidateRetriever(E5Embedder(args.e5_dir, model_file="model.onnx"), 5)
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
                    raise ValueError("expected RTX offload")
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
                    if not json.loads(worker.stdout.readline()).get("correct"):
                        raise ValueError("warmup failed")
                for i, case in enumerate(cases):
                    rows[case["id"]] = {}
                    for staged in (True, False) if i % 2 == 0 else (False, True):
                        row = measure(case, staged, worker, detector, retriever)
                        rows[case["id"]][row["arm"]] = row
                        raw.write(json.dumps(row, ensure_ascii=False) + "\n")
                        raw.flush()
                    if (i + 1) % 10 == 0:
                        print(f"{i + 1}/{len(cases)} pairs", flush=True)
            finally:
                worker.stdin.close()
                if worker.wait(timeout=30):
                    raise RuntimeError("worker exited unexpectedly")
    result = {
        "design": "Fresh live pairs. Rule chosen after the initial short-ID 120 results and fixed before replay. Alternating staged and original order on one native serial GPU worker, fresh SQLite per case and arm. Stages execute sequentially before one finalization. Wall clock includes pre-validation, transport and retries.",
        "suite": args.suite.name,
        "environment": environment,
        "suite_sha256": suite_hash,
        "model_sha256": MODEL_SHA,
        "detector": detector.identity,
        "rows_sha256": hashlib.sha256(
            (args.out / "rows.jsonl").read_bytes()
        ).hexdigest(),
        **report(rows),
    }
    (args.out / "report.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
