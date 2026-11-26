"""Read-only 120-diary detection audit, independent of identity search, Qwen and confirmation."""

import argparse
import hashlib
import json
import math
import statistics
import time
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import onnxruntime as ort

from benchmark.combined_frontend import combined_frontend
from privmask.ner import NERDetector


def audit(detector, data, *, collect_rows=False):
    metrics = {typ: Counter() for typ in ("PERSON", "ORGANIZATION", "EMAIL", "PHONE")}
    bad = []
    errors = []
    total_predictions = 0
    matching_reference_predictions = 0
    rows = []
    false_predictions = Counter()
    timings = []
    for case in data:
        started = time.perf_counter()
        try:
            predicted = [p.to_dict() for p in detector.detect(case["text"])]
        except Exception as error:
            predicted = []
            errors.append(
                (case["id"], type(error).__name__, getattr(error, "code", None))
            )
        ms = (time.perf_counter() - started) * 1000
        timings.append(ms)
        if collect_rows:
            rows.append(
                {
                    "case": case["id"],
                    "ms": round(ms, 3),
                    "spans": [
                        {k: p[k] for k in ("start", "end", "type")} for p in predicted
                    ],
                }
            )
            for p in predicted:
                if any(
                    (p["start"], p["end"], p["type"])
                    == (m["start"], m["end"], m["type"])
                    for m in case["mentions"]
                ):
                    continue
                overlaps = any(
                    p["start"] < m["end"] and m["start"] < p["end"]
                    for m in case["mentions"]
                )
                false_predictions[
                    "wrong_boundary_or_type" if overlaps else "disjoint_from_all_gold"
                ] += 1
        total_predictions += len(predicted)
        matching_reference_predictions += sum(
            any(
                p["start"] == m["start"]
                and p["end"] == m["end"]
                and p["type"] == m["type"]
                for m in case["mentions"]
                if m["source"] == "reference"
            )
            for p in predicted
        )
        for m in case["mentions"]:
            if m["source"] == "reference":
                continue
            totals = metrics[m["type"]]
            totals["gold"] += 1
            start, end = m["start"], m["end"]
            if any(
                p["type"] == m["type"] and p["start"] == start and p["end"] == end
                for p in predicted
            ):
                totals["exact_typed"] += 1
            if any(
                p["type"] == m["type"] and p["start"] <= start and end <= p["end"]
                for p in predicted
            ):
                totals["contained_typed"] += 1
            if any(p["start"] <= start and end <= p["end"] for p in predicted):
                totals["contained_any_type"] += 1
            chars = set(range(start, end))
            covered = {
                i
                for p in predicted
                for i in range(max(start, p["start"]), min(p["end"], end))
            }
            if covered == chars:
                totals["covered_union_any_type"] += 1
            else:
                totals["partial" if covered else "uncovered"] += 1
                bad.append(
                    {
                        "case": case["id"],
                        "surface": m["surface"],
                        "type": m["type"],
                        "location": [start, end],
                        "all_missing": not bool(covered),
                        "visible": "".join(
                            case["text"][i] for i in sorted(chars - covered)
                        ),
                    }
                )
    result = {
        "identity": detector.identity,
        "by_type": metrics,
        "incomplete": bad,
        "detector_errors": errors,
        "predicted": total_predictions,
        "predictions_that_exactly_match_excluded_references": matching_reference_predictions,
    }
    if collect_rows:
        result.update(
            rows=rows,
            false_predictions=dict(false_predictions),
            cases_with_incomplete_explicit_span=len({m["case"] for m in bad}),
            detector_wall_ms={
                "p50": round(statistics.median(timings), 3),
                "p95_nearest_rank": round(
                    sorted(timings)[math.ceil(0.95 * len(timings)) - 1], 3
                ),
            },
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ner-dir", type=Path, required=True)
    parser.add_argument(
        "--klue-dir",
        type=Path,
        help="Run the paired combined FP32 and KLUE FP32 comparison; include spans and timing.",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    source = Path(__file__).resolve().with_name("confirmation-diary-120-v1.json")
    raw = source.read_bytes().replace(b"\r\n", b"\n")
    data = json.loads(raw)
    if (
        len(data) != 120
        or hashlib.sha256(raw).hexdigest()
        != "f9b4e71e9deaf99c4093349372cca3b2dc9cd8b32ecf91aeb02d9306127c147c"
    ):
        raise ValueError("unexpected confirmation corpus")
    initializer = ort.InferenceSession

    def cpu_one(*args, **kwargs):
        assert kwargs["providers"] == ["CPUExecutionProvider"]
        opts = kwargs["sess_options"]
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        return initializer(*args, **kwargs)

    directory = args.ner_dir
    report = {
        "suite_sha256": hashlib.sha256(raw).hexdigest(),
        "cases": len(data),
        "onnxruntime": ort.__version__,
        "ort_cpu_threads": 1,
        "excluded_references": sum(
            m["source"] == "reference" for c in data for m in c["mentions"]
        ),
        "scope": "direct .detect(text) only, before alias repair/reference handling/candidate retrieval/Qwen/confirmation",
    }
    with patch.object(ort, "InferenceSession", side_effect=cpu_one):
        modes = (
            ("combined-fp32", "combined-klue-fp32")
            if args.klue_dir
            else ("current-int8", "combined-fp32")
        )
        for name in modes:
            manager = (
                nullcontext(NERDetector(directory, quantized=True))
                if name == "current-int8"
                else combined_frontend(args.klue_dir, precision="klue-fp32")
                if name == "combined-klue-fp32"
                else combined_frontend(directory, precision="fp32")
            )
            with manager as detector:
                if args.klue_dir:
                    detector.detect(
                        "동네 수선소에 바람이 분다. 박태혁이 우산을 접었다."
                    )
                report[name] = audit(detector, data, collect_rows=bool(args.klue_dir))
    out = args.out
    incomplete_orgs = []
    for mode in modes:
        incomplete_orgs.append(
            {
                (m["case"], *m["location"])
                for m in report[mode]["incomplete"]
                if m["type"] == "ORGANIZATION" and m["all_missing"]
            }
        )
    common_misses = len(incomplete_orgs[0] & incomplete_orgs[1])
    partial = [report[m]["by_type"]["ORGANIZATION"]["partial"] for m in modes]
    report["shared_complete_organization_misses"] = common_misses
    if args.klue_dir:
        report["modes"] = list(modes)
        report["partial_organization_misses_by_mode"] = dict(zip(modes, partial))
        report["klue_model"] = json.loads(
            (args.klue_dir / "manifest.json").read_bytes()
        )
        report["timing_method"] = (
            "One independent warmup per arm, one timed call per distinct text, arms measured sequentially; detector only, excluding model load."
        )
    else:
        report["partial_organization_misses_current_combined"] = partial
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for mode in modes:
        print(
            mode,
            report[mode]["by_type"],
            "errors",
            len(report[mode]["detector_errors"]),
        )
    print("excluded", report["excluded_references"], "digest", report["suite_sha256"])


if __name__ == "__main__":
    main()
