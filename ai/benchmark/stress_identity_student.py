"""Apply two frozen student heads to two older test suites unused in training/calibration."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import onnxruntime as ort

from benchmark.capture_student_bundles import Capture
from benchmark.confirmation_sampler_parity import policy_outcomes
from benchmark.student_identity_data import choices, read_frozen, target_mask
from benchmark.student_identity_runtime import (
    StudentOrQwenJudge,
    make_features,
    probabilities,
)
from privacy_memory.semantic import E5Embedder
from privmask.detectors import build_detector
from privmask.local import LocalStore
from privmask.retrieval import CandidateRetriever
from scripts.evaluate_diary_pipelines import SUITES, evaluate_case
from scripts.score_diary_records import rescore


def names(case):
    return (
        {t for r in case["registry"] for t in (r["canonical"], *r.get("aliases", []))}
        | set(case["new_canonicals"].values())
        | {m["surface"] for m in case["mentions"] if m["source"] == "name"}
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for k in ["assets", "e5", "suites", "heads", "out"]:
        ap.add_argument("--" + k, required=True, type=Path)
    a = ap.parse_args()
    trained = json.loads((a.heads / "result.json").read_bytes())
    frozen = json.loads(read_frozen(a.suites / "identity-student/bundles.json.gz"))
    known = set().union(*(names(x["case"]) for x in frozen))
    detector = build_detector("combined", ner_directory=a.assets)
    retriever = CandidateRetriever(E5Embedder(a.e5, model_file="model.onnx"), 5)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = opts.inter_op_num_threads = 1
    models = {}
    for name in ("gold_only", "distilled"):
        meta = trained["models"][name]["int8"]
        f = a.heads / (name + "-int8.onnx")
        assert hashlib.sha256(f.read_bytes()).hexdigest() == meta["sha256"]
        models[name] = (
            ort.InferenceSession(str(f), opts, providers=["CPUExecutionProvider"]),
            meta["threshold"],
        )
    result = {}
    for source in ("blinded-diary-v1.json", "confirmation-diary-v1.json"):
        blob = (a.suites / source).read_bytes().replace(b"\r\n", b"\n")
        cases = json.loads(blob)
        if (hashlib.sha256(blob).hexdigest(), len(cases)) != SUITES[source] or any(
            names(c) & known for c in cases
        ):
            raise ValueError("unverified or overlapping test set")
        metrics = {k: Counter() for k in models}
        bad = {k: [] for k in models}
        audited = {k: [] for k in models}
        for c in cases:
            store = LocalStore(":memory:")
            capture = Capture(wire_format="input")
            try:
                row = evaluate_case(
                    c,
                    store,
                    detector,
                    retriever,
                    capture,
                    collision_review=True,
                    early_collision_review=True,
                )
            finally:
                store.close()
            if not row["judge_calls"]:
                continue
            b = capture.observed
            all_good = {k: True for k in models}
            all_accepted = {k: True for k in models}
            for i, m in enumerate(b["mentions"]):
                os = choices(b, i)
                gold, reason = target_mask(c, b, i, os)
                feats = make_features(b, i, os)
                for k, (sess, t) in models.items():
                    met = metrics[k]
                    prob = probabilities(sess.run(None, {"features": feats})[0])
                    best = int(prob.argmax())
                    accepted = prob[best] >= t and os[best]["kind"] != "hold"
                    correct = gold[best]
                    all_good[k] &= correct
                    all_accepted[k] &= bool(accepted)
                    met["mentions"] += 1
                    met["top_correct"] += correct
                    met["accepted"] += int(accepted)
                    if accepted and not correct:
                        met["wrong_accepted"] += 1
                        bad[k].append(
                            {
                                "case": c["id"],
                                "mention": m["mention_id"],
                                "choice": os[best]["kind"],
                                "gold_group": reason,
                            }
                        )
            for k in models:
                metrics[k]["docs_called"] += 1
                metrics[k]["whole_doc_eligible"] += all_accepted[k]
                metrics[k]["eligible_doc_with_bad_choice"] += bool(
                    all_accepted[k] and not all_good[k]
                )
                if all_accepted[k] and not all_good[k]:
                    sess, t = models[k]
                    gate = StudentOrQwenJudge(
                        sess,
                        trained["models"][k]["int8"]["sha256"],
                        t,
                        Capture(wire_format="input"),
                    )
                    db = LocalStore(":memory:")
                    try:
                        issued = evaluate_case(
                            c,
                            db,
                            detector,
                            retriever,
                            gate,
                            collision_review=True,
                            early_collision_review=True,
                        )
                    finally:
                        db.close()
                    if gate.route != "student" or policy_outcomes(
                        rescore(c, issued)
                    ) != policy_outcomes(issued):
                        raise ValueError("eligible-case output audit failed")
                    audited[k].append(
                        {
                            "case": c["id"],
                            **{
                                s: issued.get(s)
                                for s in [
                                    "sent",
                                    "held",
                                    "exact",
                                    "wrong_registered_id",
                                    "false_merge",
                                    "false_split",
                                    "exposed_spans",
                                    "masked_text",
                                ]
                            },
                        }
                    )
        result[source] = {
            k: dict(
                metrics=dict(v),
                wrong=bad[k],
                actual_pipeline_on_eligible_bad=audited[k],
            )
            for k, v in metrics.items()
        }
    a.out.write_text(
        json.dumps(
            {
                "scope": "Post-hoc external stress check of fixed INT8 heads/thresholds. Independent old suites disjoint in names from train/calibration and original 24. Actual production NER/E5; all whole-document-eligible requests with any wrong proposal separately rerun to local prepare/validation/finalization and issued tokens independently rescored; no external transmission. No paired Qwen results or latency on these 60.",
                "suites": result,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
