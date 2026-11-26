"""Run the complete holdout pipeline on student proposals, reuse the real 4B result on fallback."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import onnxruntime as ort

from benchmark.compare_masking_paths import quality
from benchmark.confirmation_sampler_parity import policy_outcomes
from benchmark.student_identity_runtime import StudentOrQwenJudge
from privacy_memory.semantic import E5Embedder
from privmask.detectors import build_detector
from privmask.linking import LocalLinkJudge
from privmask.local import LocalStore
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever
from scripts.evaluate_diary_pipelines import evaluate_case
from scripts.score_diary_records import rescore


class UsePreviouslyMeasuredQwen(LocalLinkJudge):
    def decide(self, bundle):
        raise PrivacyError("use_recorded_qwen_result")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("assets", "e5", "suite", "records", "heads", "out"):
        ap.add_argument("--" + key, type=Path, required=True)
    args = ap.parse_args()
    baseline = {
        r["id"]: r
        for r in map(json.loads, args.records.read_bytes().splitlines())
        if r["arm"] == "staged"
    }
    cases = json.loads(args.suite.read_bytes())
    if {c["id"] for c in cases} != set(baseline) or len(cases) != 24:
        raise ValueError("expected separate frozen 24-diary suite")
    checked = json.loads((args.heads / "result.json").read_bytes())
    detector = build_detector("combined", ner_directory=args.assets)
    retrieval = CandidateRetriever(E5Embedder(args.e5, model_file="model.onnx"), 5)
    evidence = {}
    for name, fmt in (
        ("gold_only", "fp32"),
        ("distilled", "fp32"),
        ("distilled", "int8"),
    ):
        meta = checked["models"][name][fmt]
        f = args.heads / f"{name}-{fmt}.onnx"
        if hashlib.sha256(f.read_bytes()).hexdigest() != meta["sha256"]:
            raise ValueError("unexpected student")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = opts.inter_op_num_threads = 1
        session = ort.InferenceSession(str(f), opts, providers=["CPUExecutionProvider"])
        rows = []
        routes = {}
        changes = []
        for c in cases:
            ref = baseline[c["id"]]
            judge = StudentOrQwenJudge(
                session, meta["sha256"], meta["threshold"], UsePreviouslyMeasuredQwen()
            )
            store = LocalStore(":memory:")
            try:
                row = evaluate_case(
                    c,
                    store,
                    detector,
                    retrieval,
                    judge,
                    collision_review=True,
                    early_collision_review=True,
                )
            finally:
                store.close()
            if (row["bundle_hash"], row["detector_spans"]) != (
                ref["bundle_hash"],
                ref["detector_spans"],
            ):
                raise ValueError("upstream input drift")
            routes[c["id"]] = judge.route
            if judge.route == "qwen":
                if row.get("error") != "use_recorded_qwen_result":
                    raise ValueError("fallback was not requested")
                row = ref
            else:
                if policy_outcomes(rescore(c, row)) != policy_outcomes(row):
                    raise ValueError("rescore failed")
            if policy_outcomes(row) != policy_outcomes(ref):
                changes.append(
                    {
                        "case": c["id"],
                        "baseline_correct": ref["exact"],
                        "candidate_correct": row["exact"],
                        "baseline_sent": ref["sent"],
                        "candidate_sent": row["sent"],
                    }
                )
            rows.append(row)
        evidence[f"{name}_{fmt}"] = dict(
            routes=dict(Counter(routes.values())),
            by_case=routes,
            checked_final_quality=quality(rows),
            different_policy=changes,
        )
    result = dict(
        scope="Frozen 24 full-pipeline replay: actual combined NER, E5, registered candidates, student choice + unchanged validator and local finalization. For fallback, the matched previously measured staged 4B row is substituted after checking the candidate bundle hash. No speedup estimated; judge_calls counts logical calls, not Qwen calls.",
        baseline=quality(list(baseline.values())),
        arms=evidence,
    )
    args.out.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
