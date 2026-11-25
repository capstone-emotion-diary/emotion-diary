"""Compare three pinned Qwen3-4B GGUFs with the staged identity pipeline.

Run from ai/ with the compiled identity worker and its CUDA b11879 libraries.
Only one model runs at a time. Every masked output is independently rescored.
"""

import argparse
import hashlib
import itertools
import json
import subprocess
from collections import Counter
from pathlib import Path

from benchmark.compare_masking_paths import FIXTURES, MODEL_SHA, quality, timing
from benchmark.compare_staged_entity_refs import measure
from benchmark.confirmation_sampler_parity import policy_outcomes
from privacy_memory.semantic import E5Embedder
from privmask.detectors import build_detector
from privmask.retrieval import CandidateRetriever
from scripts.compare_detector_judges import time_to_disposition
from scripts.evaluate_diary_pipelines import summarize

ORIGINAL = "qwen_q4"
CONTROL = "bartowski_q4"
SMALL = "bartowski_q3"
QWEN_REV = "bc640142c66e1fdd12af0bd68f40445458f3869b"
BART_REV = "cb76885dc66d50759b207c5a48c4e78dfa00c638"
MODELS = {
    ORIGINAL: ("Qwen/Qwen3-4B-GGUF", QWEN_REV, "Qwen3-4B-Q4_K_M.gguf", MODEL_SHA),
    CONTROL: (
        "bartowski/Qwen_Qwen3-4B-GGUF",
        BART_REV,
        "Qwen_Qwen3-4B-Q4_K_M.gguf",
        "fbe1d5edd4ce802ae3ae7c7e4ab7d09789d697fdac1fc7929f8df4ca3c41bae3",
    ),
    SMALL: (
        "bartowski/Qwen_Qwen3-4B-GGUF",
        BART_REV,
        "Qwen_Qwen3-4B-Q3_K_M.gguf",
        "29183d72b1b4e9666287d82acb9aea189512c99cb3bf6d9c77c4a43ebcb30414",
    ),
}
SUITES = {
    "confirmation-diary-120-v1.json": (
        120,
        "f9b4e71e9deaf99c4093349372cca3b2dc9cd8b32ecf91aeb02d9306127c147c",
    ),
    "staged-independent-24-v1.json": (
        24,
        "a5fd94b0b25134e8f294d5aaa9c31c969de320eb528e220f8a728ce33e1b9666",
    ),
}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def measure_block(args, gguf, cases, detector, retriever, warm, log):
    command = [str(args.worker), str(args.backend_dir), str(gguf), "-", "-", "--stdio"]
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=log,
        text=True,
        encoding="utf-8",
    ) as worker:
        try:
            env = json.loads(worker.stdout.readline())
            if "4070 SUPER" not in env["device"] or env["gpu_model_bytes"] <= 0:
                raise ValueError(f"unexpected native placement {env}")
            for k in range(2):
                worker.stdin.write(
                    json.dumps(dict(warm, forced=False, cache=True)) + "\n"
                )
                worker.stdin.flush()
                reply = json.loads(worker.stdout.readline())
                if not isinstance(json.loads(reply["response"]).get("decisions"), list):
                    raise ValueError("could not run the fixture")
                if k == 1 and reply["cached_tokens"] != 768:
                    raise ValueError("public cache not warmed")
            for case in cases:
                yield env, measure(case, True, worker, detector, retriever)
        finally:
            worker.stdin.close()
            if worker.wait(timeout=30):
                raise RuntimeError("native worker failed")


def compare(earlier, later):
    pairs = list(zip(earlier, later, strict=True))
    if not all(
        a["id"] == b["id"]
        and a["bundle_hash"] == b["bundle_hash"]
        and a["detector_spans"] == b["detector_spans"]
        and a["judge_calls"] == b["judge_calls"]
        for a, b in pairs
    ):
        raise ValueError("changed evaluation input, candidates, or detector")

    def pair_time(cohort, metric):
        return timing([(metric(a), metric(b)) for a, b in cohort])

    ready = [(a, b) for a, b in pairs if a["sent"] and b["sent"]]
    held = [(a, b) for a, b in pairs if a.get("held") and b.get("held")]
    called = [(a, b) for a, b in pairs if a["judge_calls"]]
    return {
        "all_dispositions": pair_time(pairs, time_to_disposition),
        "both_sent": pair_time(ready, lambda r: r["ready_ms"]),
        "both_held": pair_time(held, lambda r: r["held_ms"]),
        "both_logically_called": pair_time(called, time_to_disposition),
        "both_called_and_sent": pair_time(
            [(a, b) for a, b in ready if a["judge_calls"]], lambda r: r["ready_ms"]
        ),
        "native_decode": pair_time(
            [
                (a, b)
                for a, b in called
                if all("decode_ms" in n for n in a["native"] + b["native"])
            ],
            lambda r: sum(n["decode_ms"] for n in r["native"]),
        ),
        "changed_policy": [
            a["id"] for a, b in pairs if policy_outcomes(a) != policy_outcomes(b)
        ],
        "new_wrong_autos": [
            a["id"]
            for a, b in pairs
            if b["sent"] and not b["exact"] and not (a["sent"] and not a["exact"])
        ],
        "lost_correct_auto": [
            a["id"]
            for a, b in pairs
            if a["sent"] and a["exact"] and not (b["sent"] and b["exact"])
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("worker", "backend-dir", "ner-dir", "e5-dir", "out", *MODELS):
        parser.add_argument("--" + flag.replace("_", "-"), required=True, type=Path)
    parser.add_argument(
        "--previous-rows",
        type=Path,
        help="Keep completed blocks from a resource-guarded run.",
    )
    parser.add_argument("--previous-sha256")
    args = parser.parse_args()
    if bool(args.previous_rows) != bool(args.previous_sha256):
        parser.error("previous rows and their expected hash must be supplied together")
    saved = []
    if args.previous_rows:
        if sha(args.previous_rows) != args.previous_sha256:
            raise ValueError("previous row hash mismatch")
        saved = [
            json.loads(line) for line in args.previous_rows.read_bytes().splitlines()
        ]
    reused = 0
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "rows.jsonl").open("x", encoding="utf-8") as raw:
        paths = {arm: getattr(args, arm) for arm in MODELS}
        metadata = {}
        for arm, (publisher, revision, filename, expected) in MODELS.items():
            if sha(paths[arm]) != expected:
                raise ValueError(f"incorrect weights: {arm}")
            metadata[arm] = {
                "url": f"https://huggingface.co/{publisher}/blob/{revision}/{filename}",
                "sha256": expected,
                "gguf_bytes": paths[arm].stat().st_size,
            }
        if (
            args.previous_rows
            and args.previous_rows.with_name("placements.json").is_file()
        ):
            for arm, env in json.loads(
                args.previous_rows.with_name("placements.json").read_bytes()
            ).items():
                metadata[arm]["environment"] = env
        suites = {}
        for name, (count, expected) in SUITES.items():
            payload = (FIXTURES / name).read_bytes().replace(b"\r\n", b"\n")
            cases = json.loads(payload)
            if hashlib.sha256(payload).hexdigest() != expected or len(cases) != count:
                raise ValueError(f"unexpected corpus: {name}")
            suites[name] = cases
        detector = build_detector("combined", ner_directory=args.ner_dir)
        retriever = CandidateRetriever(
            E5Embedder(args.e5_dir, model_file="model.onnx"), 5
        )
        warm_inputs = json.loads(
            (FIXTURES / "native-timing-requests.json").read_bytes()
        )
        warm = next(
            r for r in warm_inputs if r["case"] == "one" and r["format"] == "input"
        )
        output = {arm: {} for arm in MODELS}
        for i, order in enumerate(itertools.permutations(MODELS)):
            batch = [c for group in suites.values() for c in group[i::6]]
            for arm in order:
                if reused < len(saved):
                    old = saved[reused : reused + len(batch)]
                    expected_ids = [c["id"] for c in batch]
                    if [item["result"]["id"] for item in old] != expected_ids[
                        : len(old)
                    ] or any(
                        item["model"] != arm or item["block"] != i + 1 for item in old
                    ):
                        raise ValueError(
                            "saved rows do not form a prefix of the frozen order"
                        )
                    if len(old) == len(batch):
                        for item in old:
                            output[arm][item["result"]["id"]] = item["result"]
                            raw.write(json.dumps(item, ensure_ascii=False) + "\n")
                        raw.flush()
                        reused += len(old)
                        continue
                    # Discard the entire partial block, including case timings, and warm again.
                    saved = saved[:reused]
                with (args.out / f"block{i + 1}-{arm}.log").open("x") as log:
                    for env, row in measure_block(
                        args, paths[arm], batch, detector, retriever, warm, log
                    ):
                        if "environment" not in metadata[arm]:
                            metadata[arm]["environment"] = env
                            placements = {
                                k: v["environment"]
                                for k, v in metadata.items()
                                if "environment" in v
                            }
                            (args.out / "placements.json").write_text(
                                json.dumps(placements), encoding="utf-8"
                            )
                        elif env != metadata[arm]["environment"]:
                            raise ValueError(f"placement changed: {env}")
                        output[arm][row["id"]] = row
                        raw.write(
                            json.dumps(
                                {"model": arm, "block": i + 1, "result": row},
                                ensure_ascii=False,
                            )
                            + "\n"
                        )
                        raw.flush()
                print(
                    f"block {i + 1}/6, {arm}, {len(batch)} diaries complete", flush=True
                )
    study = {
        "scope": "Fresh 4070 SUPER CUDA b11879 on synthetic local diaries. Staged short references with unresolved/invalid fallback. Real NER, E5, fresh SQLite/arm/diary. No external network or phone measurement. Weights and warmup are excluded from timings.",
        "design": "Six blocks; all permutations of the three models. Each frozen suite sliced into six systematic subsets. Warm one identical public-prefix fixture twice per block and arm. Run all models once per original input; actual calls never overlap. Same-publisher Q4/Q3 is the precision contrast; official Q4/third-party Q3 also changes quantization producer. The 24 cases were locked before prior study and are not a newly blind set for this experiment.",
        "models": metadata,
        "native_worker_sha256": sha(args.worker),
        "previous_rows_sha256": args.previous_sha256,
        "reused_rows_in_whole_blocks": reused,
        "driver_sha256": sha(Path(__file__)),
        "staged_measurement_sha256": sha(
            Path(__file__).with_name("compare_staged_entity_refs.py")
        ),
        "rows_sha256": sha(args.out / "rows.jsonl"),
        "raw_directory": "ai/runtime/qwen4b-quant-20261126/results",
        "suites": {},
    }
    for name, cases in suites.items():
        arms = {arm: [output[arm][c["id"]] for c in cases] for arm in MODELS}
        study["suites"][name] = {
            "sha256": SUITES[name][1],
            "approaches": {
                arm: {
                    "quality": quality(rows),
                    "metrics": summarize(rows),
                    "routes": dict(Counter(r["route"] for r in rows)),
                    "actual_calls": sum(len(r["native"]) for r in rows),
                    "decode_steps": sum(
                        n.get("decode_calls", 0) for r in rows for n in r["native"]
                    ),
                    "native_errors": [
                        r["id"] for r in rows if any("error" in n for n in r["native"])
                    ],
                }
                for arm, rows in arms.items()
            },
            "pairs": {
                f"{a}_to_{b}": compare(arms[a], arms[b])
                for a, b in ((ORIGINAL, CONTROL), (CONTROL, SMALL), (ORIGINAL, SMALL))
            },
        }
    (args.out / "report.json").write_text(
        json.dumps(study, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
