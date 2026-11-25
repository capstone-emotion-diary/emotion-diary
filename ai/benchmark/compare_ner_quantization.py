"""Compare FP32 and INT8 of one frozen Korean PII detector before identity linking."""

import argparse
import hashlib
import json
import math
import statistics
import time
from collections import Counter
from pathlib import Path

import onnxruntime as ort

from benchmark.compare_identity_quantization import FIXTURES, SUITES
from privmask.detectors import build_detector


def distribution(values):
    return {
        "p50_ms": round(statistics.median(values), 3),
        "p95_ms": round(sorted(values)[math.ceil(0.95 * len(values)) - 1], 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ner-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise ValueError("use a new output file")
    models = {
        arm: build_detector(
            "combined", ner_directory=args.ner_dir, quantized=arm == "int8"
        )
        for arm in ("fp32", "int8")
    }
    for model in models.values():
        model.detect("파란 길을 지나 책상에 새로 받은 연필을 두었다.")
    meta = json.loads((args.ner_dir / "manifest.json").read_bytes())
    report = {
        "scope": "PC CPU, ONNX Runtime, combined production detector only, before alias expansion, resolver, commit and wire. No handset timings. Six repetitions per arm per input; alternating order; report per-diary median then p50/p95. Explicit PERSON/ORGANIZATION names and aliases only.",
        "onnxruntime": ort.__version__,
        "onnx_provider": models["fp32"].ner.session.get_providers()[0],
        "intra_op_threads": models["fp32"]
        .ner.session.get_session_options()
        .intra_op_num_threads,
        "model": meta["repository"],
        "revision": meta["revision"],
        "files": {
            f: {
                "bytes": (args.ner_dir / f).stat().st_size,
                "sha256": meta["files_sha256"][f],
            }
            for f in ("model.onnx", "model_int8.onnx")
        },
        "suites": {},
    }
    for name, (count, expected) in SUITES.items():
        raw = (FIXTURES / name).read_bytes().replace(b"\r\n", b"\n")
        cases = json.loads(raw)
        if len(cases) != count or hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("wrong synthetic input")
        timings, misses, counts, rows = (
            {a: [] for a in models},
            {a: set() for a in models},
            {a: Counter() for a in models},
            [],
        )
        for i, c in enumerate(cases):
            spans, elapsed = {}, {a: [] for a in models}
            for rep in range(6):
                for arm in (
                    list(models) if (i + rep) % 2 == 0 else list(reversed(models))
                ):
                    start = time.perf_counter()
                    found = models[arm].detect(c["text"])
                    elapsed[arm].append((time.perf_counter() - start) * 1000)
                    snapshot = tuple(
                        (m.start, m.end, m.type)
                        for m in found
                        if m.type in ("PERSON", "ORGANIZATION")
                    )
                    if arm in spans and snapshot != spans[arm]:
                        raise ValueError("inconsistent span output")
                    spans[arm] = snapshot
            gold = {
                (m["start"], m["end"], m["type"])
                for m in c["mentions"]
                if m["type"] in ("PERSON", "ORGANIZATION")
                and m["source"] != "reference"
            }
            uncertain_ref = {
                (m["start"], m["end"], m["type"])
                for m in c["mentions"]
                if m["source"] == "reference"
            }
            for arm, found in spans.items():
                timings[arm].append(statistics.median(elapsed[arm]))
                extra = set(found) - gold - uncertain_ref
                counts[arm]["spurious_or_wrong_boundary"] += len(extra)
                covered = set().union(*(set(range(a, b)) for a, b, _ in found))
                counts[arm]["exact"] += len(gold & set(found))
                counts[arm]["gold"] += len(gold)
                for a, b, t in gold:
                    if not set(range(a, b)) <= covered:
                        misses[arm].add((c["id"], a, b, t))
                        counts[arm][
                            "fully_missed"
                            if set(range(a, b)).isdisjoint(covered)
                            else "partially_missed"
                        ] += 1
            rows.append(
                {
                    "case": c["id"],
                    "fp32": spans["fp32"],
                    "int8": spans["int8"],
                    "median_ms": {a: round(timings[a][-1], 3) for a in models},
                }
            )
        report["suites"][name] = {
            "cases": count,
            "suite_sha256": expected,
            "metrics": {a: dict(c) for a, c in counts.items()},
            "cpu_time": {a: distribution(t) for a, t in timings.items()},
            "p50_paired_fp32_minus_int8_ms": round(
                statistics.median(
                    a - b for a, b in zip(*timings.values(), strict=True)
                ),
                3,
            ),
            "changed_span_documents": [
                r["case"] for r in rows if r["fp32"] != r["int8"]
            ],
            "newly_incomplete": sorted(misses["int8"] - misses["fp32"]),
            "newly_fully_covered": sorted(misses["fp32"] - misses["int8"]),
            "rows": rows,
        }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
