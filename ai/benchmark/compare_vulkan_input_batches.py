"""Measure physical prompt batch size on one RTX Vulkan device with Qwen3-4B."""

import argparse
import hashlib
import itertools
import json
import os
import platform
import statistics
import subprocess
from pathlib import Path

MODEL_SHA = "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5"
BATCHES = (64, 128, 256)
PROMPTS = (768, 1024)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("binary", "gguf", "out"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--device", required=True)
    args = parser.parse_args()
    exe = args.binary.resolve(strict=True)
    gguf = args.gguf.resolve(strict=True)
    if digest(gguf) != MODEL_SHA:
        raise ValueError("expected the pinned study GGUF")
    args.out.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ)
    env["PATH"] = str(exe.parent) + os.pathsep + env.get("PATH", "")
    settings = [
        "-m",
        gguf.name,
        "-b",
        "256",
        "-t",
        "2",
        "-ngl",
        "99",
        "-dev",
        args.device,
        "-sm",
        "none",
        "-ctk",
        "f16",
        "-ctv",
        "f16",
        "-fa",
        "on",
        "-nkvo",
        "0",
        "-nopo",
        "0",
        "-p",
        "768,1024",
        "-n",
        "0",
        "-d",
        "768",
        "-r",
        "2",
        "-o",
        "json",
    ]
    rows = []
    for block, order in enumerate(itertools.permutations(BATCHES), start=1):
        for batch in order:
            stem = args.out / f"block{block}-ub{batch}"
            result = subprocess.run(
                [str(exe), *settings, "-ub", str(batch)],
                capture_output=True,
                timeout=150,
                env=env,
                cwd=gguf.parent,
            )
            stem.with_suffix(".stderr").write_bytes(result.stderr)
            stem.with_suffix(".json").write_bytes(result.stdout)
            result.check_returncode()
            output = json.loads(result.stdout)
            assert {r["n_prompt"] for r in output} == set(PROMPTS) and len(output) == 2
            for r in output:
                assert "4070 SUPER" in r["gpu_info"] and r["devices"] == args.device
                assert (
                    r["build_commit"].startswith("c49edf") and "Vulkan" in r["backends"]
                )
                assert r["n_depth"] == 768 and r["n_gen"] == 0 and r["n_threads"] == 2
                assert r["n_batch"] == 256 and r["n_ubatch"] == batch
                assert r["flash_attn"] == 1 and r["type_k"] == r["type_v"] == "f16"
                assert r["n_gpu_layers"] == 99 and not r["no_kv_offload"]
                assert len(r["samples_ns"]) == 2
                rows.append(
                    dict(
                        block=block,
                        batch=batch,
                        prompt=r["n_prompt"],
                        ms=[v / 1e6 for v in r["samples_ns"]],
                    )
                )
        print(f"Vulkan input block {block}/6 complete", flush=True)

    metrics = []
    for length in PROMPTS:
        by_size = {
            b: [
                statistics.mean(r["ms"])
                for r in rows
                if r["prompt"] == length and r["batch"] == b
            ]
            for b in BATCHES
        }
        for size, elapsed in by_size.items():
            reference = by_size[256]
            metrics.append(
                {
                    "prompt_tokens": length,
                    "physical_batch": size,
                    "median_of_block_means_ms": round(statistics.median(elapsed), 3),
                    "median_paired_difference_vs_256_ms": round(
                        statistics.median(
                            v - ref for v, ref in zip(elapsed, reference, strict=True)
                        ),
                        3,
                    ),
                    "blocks_faster_than_256": sum(
                        v < ref for v, ref in zip(elapsed, reference, strict=True)
                    ),
                }
            )
    data = {
        "scope": "RTX 4070 SUPER Windows Vulkan pure prefill; synthetic tokens, no masking, phone or prefix-restore measurement.",
        "design": "Six permutations of 64/128/256, two measured draws per prompt per process. Includes first block.",
        "prior_context": 768,
        "logical_batch": 256,
        "gpu_layers_requested": 99,
        "weight_sha256": MODEL_SHA,
        "host": platform.platform(),
        "engine_build": "b11879-c49edf096",
        "executable_sha256": digest(exe),
        "device": args.device,
        "results": metrics,
        "observations": rows,
    }
    (args.out / "summary.json").write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(metrics))


if __name__ == "__main__":
    main()
