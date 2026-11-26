"""Audit the three two-stage model runs and optional simultaneous full-pipeline prefix."""

import argparse
import json
from pathlib import Path

from benchmark.confirmation_sampler_parity import distribution, policy_outcomes
from benchmark.split_mobile_mask_judges import SUITE_SHA, hash_file
from privmask.cli import output
from scripts.compare_detector_judges import time_to_disposition


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--direct-gemma", type=Path)
    args = parser.parse_args()
    evidence = {}
    outcomes = {}
    upstream = None
    for arm in ("qwen", "gemma", "hoin"):
        d = args.runs / ("split-" + arm)
        result = json.loads((d / "result.json").read_bytes())
        rows = {r["id"]: r for r in result["rows"]}
        bundles = {
            cid: (r["detector_spans"], r["bundle_hash"]) for cid, r in rows.items()
        }
        if upstream is not None and upstream != bundles:
            raise ValueError("upstream drift")
        upstream = bundles
        times = [r["measured_judge_ms"] for r in rows.values() if r["judge_calls"]]
        if len(rows) != 24 or len(times) != 19:
            raise ValueError("missing observations")
        setups = list(result["provenance"].values())
        s = setups[-1]
        stats = list(map(json.loads, (d / "host.jsonl").read_bytes().splitlines()))
        evidence[arm] = dict(
            quality=result["quality"],
            model_stage_ms=distribution(times),
            n=len(times),
            model_sha=s["model"],
            adapter_sha=s["lora"],
            cuda=s["device"],
            probe=s["probe"],
            adapter_scale=[ad["scale"] for ad in s["active_adapters"]],
            min_host_ram_free_mib=min(x["ramMiB"] for x in stats),
            min_gpu_free_mib=min(x["gpuMiB"] for x in stats),
            max_gpu_temp_c=max(x["tempC"] for x in stats),
            warmups=[setup["warm_id"] for setup in setups],
            measured_input_hash=hash_file(d / "inferences.jsonl"),
            validation_rows_hash=hash_file(d / "result.json"),
        )
        outcomes[arm] = rows
    if evidence["gemma"]["model_sha"] != evidence["hoin"]["model_sha"] or evidence[
        "hoin"
    ]["adapter_scale"] != [1.0]:
        raise ValueError("not a verified paired adapter")
    rows = {
        cid: {
            arm: {
                k: r[cid].get(k)
                for k in (
                    "exact",
                    "sent",
                    "held",
                    "wrong_registered_id",
                    "false_merge",
                    "false_split",
                    "exposed_spans",
                    "measured_judge_ms",
                )
            }
            for arm, r in outcomes.items()
        }
        for cid in sorted(upstream)
    }
    compared = {
        arm: [
            cid
            for cid in sorted(upstream)
            if policy_outcomes(outcomes["gemma"][cid])
            != policy_outcomes(outcomes[arm][cid])
        ]
        for arm in ("qwen", "hoin")
    }
    prefix = None
    if args.direct_gemma:
        observed = json.loads(args.direct_gemma.read_bytes())["input"]
        diffs = [
            r["id"]
            for r in observed
            if r["bundle_hash"] != outcomes["gemma"][r["id"]]["bundle_hash"]
            or policy_outcomes(r) != policy_outcomes(outcomes["gemma"][r["id"]])
        ]
        prefix = dict(
            n=len(observed),
            measurement="Separately measured, simultaneous detection-to-ready/hold. A RAM guard interrupted a full-model desktop run after this prefix; do not use as a paired 24-case estimate.",
            different_outcomes_or_bundles=diffs,
            capture_sha=hash_file(args.direct_gemma),
            disposition_ms=distribution([time_to_disposition(r) for r in observed]),
            ready_ms=distribution([r["ready_ms"] for r in observed if r["sent"]]),
        )
    output(
        dict(
            scope="24 synthetic Korean diaries. Each remaining model request has the identical real production candidate bundle. In separate, sequential native Windows CUDA b11879 sessions on RTX 4070 SUPER, two CPU threads, lazy embedding reads, Google QAT Q4_0 base ± Korean SFT rank-16 LoRA versus Qwen3-4B Q4_K_M. Judge-only timings include local tokenization and model generation. Whole-pipeline issued tokens independently validated with real NER, E5, validator and local restoration after the model is unloaded. No Android or whole-pipeline time inferred. Single warmed pass, other ordinary desktop workloads active; no repeated randomized model blocks.",
            suite_sha=SUITE_SHA,
            arms=evidence,
            different_issued_or_eligibility_outcomes_from_gemma=compared,
            direct_gemma_prefix=prefix,
            cases=rows,
        ),
        args.out,
    )


if __name__ == "__main__":
    main()
