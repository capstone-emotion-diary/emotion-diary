"""Recreate the actual pre-judge bundles; assert parity with full pipeline traces."""

import argparse
import json
from pathlib import Path

from privacy_memory.semantic import E5Embedder
from privmask.detectors import build_detector
from privmask.linking import LocalLinkJudge
from privmask.local import LocalStore
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever
from scripts.evaluate_diary_pipelines import evaluate_case


class Capture(LocalLinkJudge):
    def decide(self, bundle):
        self.observed = bundle
        raise PrivacyError("offline_student_capture")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("assets", "e5", "suites", "runs", "output"):
        ap.add_argument("--" + key, type=Path, required=True)
    a = ap.parse_args()
    detector = build_detector("combined", ner_directory=a.assets)
    retriever = CandidateRetriever(E5Embedder(a.e5, model_file="model.onnx"), 5)
    corpus = []
    for suite, trace in [
        ("confirmation-diary-120-v1", "staged"),
        ("staged-independent-24-v1", "staged-independent-24"),
    ]:
        path = a.runs / trace / "rows.jsonl"
        baseline = {
            x["id"]: x
            for x in map(json.loads, path.read_bytes().splitlines())
            if x["arm"] == "baseline"
        }
        cases = json.loads((a.suites / (suite + ".json")).read_bytes())
        if set(baseline) != {case["id"] for case in cases}:
            raise ValueError("incomplete baseline")
        for case in cases:
            ref = baseline[case["id"]]
            if not ref["judge_calls"]:
                continue
            judge, store = Capture(wire_format="input"), LocalStore(":memory:")
            try:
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
            if (row["bundle_hash"], row["detector_spans"]) != (
                ref["bundle_hash"],
                ref["detector_spans"],
            ):
                raise ValueError("mismatch in actual judge inputs: " + case["id"])
            corpus.append(
                dict(
                    suite=suite,
                    case=case,
                    bundle=judge.observed,
                    bundle_hash=row["bundle_hash"],
                )
            )
    a.output.write_text(json.dumps(corpus, ensure_ascii=False), encoding="utf-8")
    print(f"Captured and verified {len(corpus)} bundles", flush=True)


if __name__ == "__main__":
    main()
