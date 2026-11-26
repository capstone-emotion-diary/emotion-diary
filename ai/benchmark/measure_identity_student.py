"""Paired full-pipeline execution of staged Qwen vs the gated INT8 student on frozen 24."""

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import numpy as np
import onnxruntime as ort

from benchmark import compare_staged_entity_refs as staged
from benchmark.compare_masking_paths import FIXTURES, quality, timing
from benchmark.confirmation_sampler_parity import policy_outcomes
from benchmark.student_identity_data import TEACHER_SHA
from benchmark.student_identity_runtime import StudentOrQwenJudge
from privacy_memory.semantic import E5Embedder
from privmask.detectors import build_detector
from privmask.retrieval import CandidateRetriever
from scripts.compare_detector_judges import time_to_disposition


class TracedStudent(StudentOrQwenJudge):
    answer = None

    def decide(self, bundle):
        self.answer = super().decide(bundle)
        return self.answer


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for key in (
        "assets",
        "e5",
        "suite",
        "records",
        "heads",
        "worker",
        "backend-dir",
        "gguf",
        "out",
    ):
        ap.add_argument("--" + key, type=Path, required=True)
    ap.add_argument(
        "--stress",
        type=Path,
        help="Frozen eligible-but-incorrect student cases for a post-hoc Qwen comparison",
    )
    a = ap.parse_args()
    a.out.mkdir(exist_ok=False, parents=True)
    with a.gguf.open("rb") as fp:
        if hashlib.file_digest(fp, "sha256").hexdigest() != TEACHER_SHA:
            raise ValueError("unexpected Qwen")
    raw = json.loads((a.heads / "result.json").read_bytes())
    head = raw["models"]["distilled"]["int8"]
    f = a.heads / "distilled-int8.onnx"
    if hashlib.sha256(f.read_bytes()).hexdigest() != head["sha256"]:
        raise ValueError("unexpected student")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = opts.inter_op_num_threads = 1
    model = ort.InferenceSession(str(f), opts, providers=["CPUExecutionProvider"])
    old = {
        r["id"]: r
        for r in map(json.loads, a.records.read_bytes().splitlines())
        if r["arm"] == "staged"
    }
    cases = json.loads(a.suite.read_bytes())
    if {c["id"] for c in cases} != set(old) or len(cases) != 24:
        raise ValueError("unexpected suite")
    expected = "a5fd94b0b25134e8f294d5aaa9c31c969de320eb528e220f8a728ce33e1b9666"
    if (
        hashlib.sha256(a.suite.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        != expected
    ):
        raise ValueError("unexpected holdout revision")
    detector = build_detector("combined", ner_directory=a.assets)
    retrieval = CandidateRetriever(E5Embedder(a.e5, model_file="model.onnx"), 5)
    base_judge = staged.StagedJudge
    rows = []
    with (
        (a.out / "engine.log").open("x") as log,
        (a.out / "rows.jsonl").open("x", encoding="utf-8") as outfile,
    ):
        with subprocess.Popen(
            [str(a.worker), str(a.backend_dir), str(a.gguf), "-", "-", "--stdio"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            text=True,
            encoding="utf-8",
        ) as worker:
            try:
                env = json.loads(worker.stdout.readline())
                if "4070 SUPER" not in env["device"] or not env["gpu_model_bytes"]:
                    raise ValueError("no RTX model placement")
                samples = json.loads(
                    (FIXTURES / "native-timing-requests.json").read_bytes()
                )
                warm = next(
                    r for r in samples if r["case"] == "one" and r["format"] == "input"
                )
                for _ in range(2):
                    worker.stdin.write(
                        json.dumps(dict(warm, forced=False, cache=True)) + "\n"
                    )
                    worker.stdin.flush()
                    if not json.loads(worker.stdout.readline()).get("correct"):
                        raise ValueError("warmup failed")
                model.run(
                    None,
                    {
                        "features": np.zeros(
                            (2, model.get_inputs()[0].shape[1]), dtype=np.float32
                        )
                    },
                )
                for i, c in enumerate(cases):
                    pair = {}
                    for arm in (
                        ["baseline", "student"]
                        if i % 2 == 0
                        else ["student", "baseline"]
                    ):
                        fallback = base_judge(True)
                        judge = (
                            TracedStudent(
                                model, head["sha256"], head["threshold"], fallback
                            )
                            if arm == "student"
                            else fallback
                        )
                        with patch.object(staged, "StagedJudge", return_value=judge):
                            r = staged.measure(c, True, worker, detector, retrieval)
                        if (
                            r["bundle_hash"] != old[c["id"]]["bundle_hash"]
                            or r["detector_spans"] != old[c["id"]]["detector_spans"]
                        ):
                            raise ValueError("upstream drift")
                        if arm == "baseline" and policy_outcomes(r) != policy_outcomes(
                            old[c["id"]]
                        ):
                            raise ValueError("baseline disagrees with recorded release")
                        r["arm"] = arm
                        pair[arm] = r
                        outfile.write(json.dumps(r, ensure_ascii=False) + "\n")
                        outfile.flush()
                    rows.append((pair["baseline"], pair["student"]))
                if a.stress:
                    targeted = audit_stress(
                        a, head, model, base_judge, worker, detector, retrieval
                    )
                    (a.out / "targeted-stress.json").write_text(
                        json.dumps(targeted, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
            finally:
                worker.stdin.close()
                if worker.wait(timeout=30):
                    raise ValueError("worker failed")
    groups = {
        "all": rows,
        "joint_ready": [(x, y) for x, y in rows if x["sent"] and y["sent"]],
        "joint_held": [(x, y) for x, y in rows if x.get("held") and y.get("held")],
        "student_taken": [(x, y) for x, y in rows if y["route"] == "student"],
        "student_fallback": [(x, y) for x, y in rows if y["route"] == "qwen"],
    }
    result = dict(
        scope="One real warmed, alternating two-arm run per frozen diary, NER + E5 + native Qwen/student + local prepare/finalize; excludes model load and network. Both arms share the same Qwen worker; separate SQLite per arm and diary. PC only.",
        suite_sha=expected,
        model=TEACHER_SHA,
        head=head["sha256"],
        env=env,
        thresholds=head["threshold"],
        baseline=quality([x for x, _ in rows]),
        student=quality([y for _, y in rows]),
        routing=dict(Counter(y["route"] for _, y in rows)),
        physical_qwen_calls={
            arm: sum(len(pair[i]["native"]) for pair in rows)
            for i, arm in enumerate(["baseline", "student"])
        },
        policy_changed=[
            x["id"] for x, y in rows if policy_outcomes(x) != policy_outcomes(y)
        ],
        pending_changed=[
            x["id"]
            for x, y in rows
            if x.get("pending_sha256") != y.get("pending_sha256")
        ],
        timings_ms={
            k: timing([(time_to_disposition(x), time_to_disposition(y)) for x, y in v])
            for k, v in groups.items()
        },
        raw_sha256=hashlib.sha256((a.out / "rows.jsonl").read_bytes()).hexdigest(),
    )
    (a.out / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def audit_stress(a, head, model, base_judge, worker, detector, retrieval):
    prior = json.loads(a.stress.read_bytes())["suites"]
    audited = {}
    for suite, results in prior.items():
        fixed = {
            r["case"]: r
            for r in results["distilled"]["actual_pipeline_on_eligible_bad"]
        }
        for case in json.loads((a.suite.parent / suite).read_bytes()):
            case_id = case["id"]
            if case_id not in fixed:
                continue
            qwen = staged.measure(case, True, worker, detector, retrieval)
            gate = TracedStudent(
                model, head["sha256"], head["threshold"], base_judge(True)
            )
            with patch.object(staged, "StagedJudge", return_value=gate):
                student = staged.measure(case, True, worker, detector, retrieval)
            keys = tuple(k for k in fixed[case_id] if k != "case")
            if student["route"] != "student" or any(
                student.get(k) != fixed[case_id][k] for k in keys
            ):
                raise ValueError("stress-case replay disagrees with live student")
            if (qwen["bundle_hash"], qwen["detector_spans"]) != (
                student["bundle_hash"],
                student["detector_spans"],
            ):
                raise ValueError("unpaired stress-case input")
            audited[case_id] = {
                arm: {k: row.get(k) for k in keys}
                for arm, row in (("baseline", qwen), ("distilled", student))
            }
    return {
        "scope": "Post-hoc comparison restricted to cases chosen for a known error under the frozen student. Both models run live on the same upstream input and both sets of issued tokens independently rescored. These selected cases cannot estimate a population error rate.",
        "cases": audited,
    }


if __name__ == "__main__":
    main()
