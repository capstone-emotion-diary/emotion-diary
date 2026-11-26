"""Train a small per-option identity scorer on real candidate lists and evaluate it locally.

The student consumes numeric context and retrieval features after NER/E5. It neither
creates spans nor issues identifiers. Fit, threshold calibration, and external test
diaries are separate. The trained heads are benchmark artifacts, not app defaults.
"""

import argparse
import hashlib
import json
import math
import statistics
import time
from collections import Counter
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import torch
from onnxruntime.quantization import QuantType, quantize_dynamic

from benchmark.student_identity_data import (
    TEACHER_SHA,
    choices,
    prompt,
    read_frozen,
    target_mask,
)
from benchmark.student_identity_runtime import make_features, probabilities

FIXED_SEED = 731
TEMPERATURE = 2.0
HIDDEN = 24
THRESHOLDS = (0.50, 0.60, 0.70, 0.80, 0.90, 0.95, 0.98, 0.99, 0.999)


class Scorer(torch.nn.Module):
    def __init__(self, n):
        super().__init__()
        self.w1 = torch.nn.Parameter(torch.empty(n, HIDDEN))
        self.b1 = torch.nn.Parameter(torch.zeros(HIDDEN))
        self.w2 = torch.nn.Parameter(torch.empty(HIDDEN, 1))
        self.b2 = torch.nn.Parameter(torch.zeros(1))
        torch.nn.init.xavier_uniform_(self.w1)
        torch.nn.init.xavier_uniform_(self.w2)

    def forward(self, x):
        return ((x @ self.w1 + self.b1).relu() @ self.w2 + self.b2).squeeze(-1)


def nouns(case):
    return (
        {s for r in case["registry"] for s in [r["canonical"], *r.get("aliases", [])]}
        | set(case["new_canonicals"].values())
        | {m["surface"] for m in case["mentions"] if m["source"] == "name"}
    )


def groups(rows):
    # Split whole diaries. Shared written names, aliases or family labels link diaries.
    merged = []
    for batch in rows:
        case = batch["case"]
        keys = {"name/" + n for n in nouns(case)} | {"family/" + case["family"]}
        ids = {case["id"]}
        relevant = [g for g in merged if g[0] & keys]
        for group in relevant:
            merged.remove(group)
            keys |= group[0]
            ids |= group[1]
        merged.append((keys, ids))
    return sorted(
        merged,
        key=lambda g: hashlib.sha256(("student-731/" + min(g[1])).encode()).digest(),
    )


def dataset(bundles, responses):
    train = [g for g in bundles if not g["case"]["id"].startswith("blind24-")]
    test = [g for g in bundles if g["case"]["id"].startswith("blind24-")]
    split = groups(train)
    dev_ids = set().union(*(ids for _, ids in split[::5]))

    def named(groups):
        return set().union(*(nouns(g["case"]) for g in groups))

    if named(train) & named(test) or named(
        [g for g in train if g["case"]["id"] in dev_ids]
    ) & named([g for g in train if g["case"]["id"] not in dev_ids]):
        raise ValueError("name leakage")
    teacher = {(r["case"], r["i"]): r for r in responses}
    result = []
    for g in bundles:
        c, b = g["case"], g["bundle"]
        cid = c["id"]
        part = (
            "test"
            if cid.startswith("blind24-")
            else "dev"
            if cid in dev_ids
            else "train"
        )
        for i, m in enumerate(b["mentions"]):
            q = teacher.pop((cid, i))
            opts = choices(b, i)
            if (
                q["bundle_sha256"] != g["bundle_hash"]
                or q["prompt_sha256"]
                != hashlib.sha256(prompt(b, i, opts).encode()).hexdigest()
            ):
                raise ValueError("teacher response mismatch")
            gold, reason = target_mask(c, b, i, opts)
            probs = np.array(q["teacher_T2"], dtype=np.float32)
            if (
                len(probs) != len(opts)
                or not np.isclose(probs.sum(), 1.0)
                or (probs < 0).any()
            ):
                raise ValueError("invalid teacher distribution")
            result.append(
                dict(
                    case=cid,
                    i=i,
                    part=part,
                    b=b,
                    opts=opts,
                    gold=np.array(gold),
                    reason=reason,
                    p=probs,
                    features=make_features(b, i, opts),
                )
            )
    if teacher:
        raise ValueError("unused teacher distributions")
    return result


def train_model(items, distilled, seed):
    torch.manual_seed(seed)
    model = Scorer(items[0]["features"].shape[1])
    cap = max(len(r["opts"]) for r in items)
    x = torch.zeros(len(items), cap, model.w1.shape[0])
    mask = torch.zeros(len(items), cap, dtype=torch.bool)
    good = mask.clone()
    teacher = torch.zeros(len(items), cap)
    for i, r in enumerate(items):
        n = len(r["opts"])
        x[i, :n] = torch.from_numpy(r["features"])
        mask[i, :n] = True
        good[i, :n] = torch.from_numpy(r["gold"])
        teacher[i, :n] = torch.from_numpy(r["p"])
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.007, weight_decay=0.025)
    for _ in range(100):
        scores = model(x).masked_fill(~mask, -10000.0)
        gold_loss = (
            scores.logsumexp(1) - scores.masked_fill(~good, -10000).logsumexp(1)
        ).mean()
        soft_ce = -(teacher * (scores / TEMPERATURE).log_softmax(1)).sum(1).mean()
        loss = (
            0.50 * gold_loss + 0.50 * TEMPERATURE**2 * soft_ce
            if distilled
            else gold_loss
        )
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
    return model.eval()


def evaluate(items, predictions, threshold):
    counts = Counter()
    errors = []
    for item, prob in zip(items, predictions, strict=True):
        top = int(prob.argmax())
        kind = item["opts"][top]["kind"]
        good = bool(item["gold"][top])
        counts["correct_choice"] += good
        counts["teacher_agreement"] += top == int(item["p"].argmax())
        if kind == "hold":
            counts["predicted_hold"] += 1
        if prob[top] >= threshold and kind != "hold":
            counts["auto_choice"] += 1
            counts["wrong_auto"] += not good
            counts["wrong_existing"] += not good and kind == "existing"
            counts["unsafe_on_ambiguous_or_unmatched"] += item["gold"][-1] and not good
            if not good:
                errors.append(f"{item['case']}/{item['i'] + 1}")
    return dict(
        mentions=len(items),
        correct_choice=int(counts["correct_choice"]),
        teacher_agreement=int(counts["teacher_agreement"]),
        predicted_hold=int(counts["predicted_hold"]),
        accepted=int(counts["auto_choice"]),
        wrong_accepted=int(counts["wrong_auto"]),
        wrong_existing_accepted=int(counts["wrong_existing"]),
        unsafe_ambiguous_or_unmatched=int(counts["unsafe_on_ambiguous_or_unmatched"]),
        wrong_accepted_examples=errors,
    )


def calibrate(items, pp):
    for t in THRESHOLDS:
        scores = evaluate(items, pp, t)
        if scores["accepted"] >= 5 and scores["wrong_accepted"] == 0:
            return t
    return 1.01


def session(path):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = opts.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])


def export_head(model, directory, name):
    f = directory / (name + "-fp32.onnx")
    q = directory / (name + "-int8.onnx")
    torch.onnx.export(
        model,
        torch.zeros(2, model.w1.shape[0]),
        f,
        input_names=["features"],
        output_names=["scores"],
        dynamic_axes={"features": {0: "options"}, "scores": {0: "options"}},
        opset_version=17,
        dynamo=False,
    )
    quantize_dynamic(
        f,
        q,
        weight_type=QuantType.QInt8,
        per_channel=True,
        op_types_to_quantize=["MatMul"],
    )
    ops = Counter(n.op_type for n in onnx.load(q).graph.node)
    if ops["MatMulInteger"] != 2 or ops["DynamicQuantizeLinear"] != 2:
        raise ValueError("both layers must use actual INT8 matrix kernels")
    return dict(fp32=f, int8=q)


def timing(items, sessions):
    by_doc = {}
    for item in items:
        by_doc.setdefault(item["case"], []).append(item)
    results = {k: [] for k in sessions}

    def run(sess, records):
        for r in records:
            # Recompute choices and all features; no gold, teacher or cached features.
            opts = choices(r["b"], r["i"])
            matrix = make_features(r["b"], r["i"], opts)
            probabilities(sess.run(None, {"features": matrix})[0]).argmax()

    for sess in sessions.values():
        run(sess, next(iter(by_doc.values())))
    for n in range(10):
        for j, records in enumerate(by_doc.values()):
            order = list(sessions) if (n + j) % 2 == 0 else list(reversed(sessions))
            for name in order:
                start = time.perf_counter_ns()
                run(sessions[name], records)
                results[name].append((time.perf_counter_ns() - start) / 1e6)
    return {
        k: dict(
            n=len(v),
            p50=round(statistics.median(v), 4),
            p95=round(sorted(v)[math.ceil(0.95 * len(v)) - 1], 4),
        )
        for k, v in results.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seed-sensitivity",
        action="store_true",
        help="Run four additional paired training seeds; do not select a new checkpoint.",
    )
    for flag in ("bundles", "teacher", "out"):
        parser.add_argument("--" + flag, type=Path, required=True)
    a = parser.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(1)
    docs = json.loads(read_frozen(a.bundles))
    rows = dataset(
        docs, [json.loads(line) for line in read_frozen(a.teacher).splitlines()]
    )
    parts = {s: [r for r in rows if r["part"] == s] for s in ("train", "dev", "test")}
    if a.seed_sensitivity:
        seeds = {}
        for seed in (731, 213, 482, 1577, 4201):
            arms = {}
            for label in ("gold_only", "distilled"):
                head = train_model(parts["train"], label == "distilled", seed)
                with torch.inference_mode():
                    scored = {
                        split: [
                            probabilities(
                                head(torch.from_numpy(row["features"])).numpy()
                            )
                            for row in part
                        ]
                        for split, part in parts.items()
                        if split in ("dev", "test")
                    }
                t = calibrate(parts["dev"], scored["dev"])
                metric = evaluate(parts["test"], scored["test"], t)
                arms[label] = dict(
                    threshold=t,
                    correct_top=metric["correct_choice"],
                    accepted=metric["accepted"],
                    wrong_accepted=metric["wrong_accepted"],
                )
            seeds[seed] = arms
        scope = "Post-hoc robustness check, no seed selected; fixed initial split, 100 steps, same teacher and dev threshold rule. Five paired initializations including the originally chosen model. PyTorch float scoring."
        (a.out / "seeds.json").write_text(
            json.dumps({"scope": scope, "seeds": seeds}, indent=2) + "\n",
            encoding="utf-8",
        )
        return
    results = dict(
        teacher_sha=TEACHER_SHA,
        teacher_temperature=TEMPERATURE,
        teacher_protocol="Single forced A/B/... token; uniform +64 bias; top_k disabled, top_p=1, min_p=0. Normalize after sampling over all allowed one-token choices. Distinct teacher prompt from the production full-JSON Qwen judge.",
        student="Per-option MLP on retrieval, Korean string overlap, mention/candidate structure. It consumes precomputed E5 similarities; no text-generation loop.",
        training="100 full-batch AdamW steps, seed 731, 24 hidden units, lr=.007, decay=.025; KD 50% set-valued gold loss and 50% teacher cross-entropy times T². Identical input and optimizer for hard-gold control.",
        calibration="Lowest fixed threshold (0.5/0.6/0.7/0.8/0.9/0.95/0.98/0.99/0.999) with >=5 accepted non-hold choices and 0 wrong on dev, else reject all. Conditional mention-level results only; cannot send.",
        target="Link to any exact same gold existing candidate or true antecedent; new only on first mention of new group. Ambiguous/off-span/target-absent must hold. Judged per mention, no downstream evidence/validator/finalization timing.",
        data_files_sha256={
            k: hashlib.sha256(read_frozen(f)).hexdigest()
            for k, f in [("candidate_bundles", a.bundles), ("soft_targets", a.teacher)]
        },
        parts={
            k: dict(
                diaries=len({r["case"] for r in v}),
                mentions=len(v),
                labels=dict(Counter(r["reason"] for r in v)),
                diary_ids=sorted({r["case"] for r in v}),
            )
            for k, v in parts.items()
        },
        teacher_full_argmax={
            k: evaluate(v, [r["p"] for r in v], 0) for k, v in parts.items()
        },
        models={},
    )
    for name in ("gold_only", "distilled"):
        model = train_model(parts["train"], name == "distilled", FIXED_SEED)
        files = export_head(model, a.out, name)
        sessions = {key: session(f) for key, f in files.items()}
        stats, predictions = {}, {}
        for key, sess in sessions.items():
            pred = {
                k: [
                    probabilities(sess.run(None, {"features": r["features"]})[0])
                    for r in v
                ]
                for k, v in parts.items()
            }
            predictions[key] = pred
            t = (
                calibrate(parts["dev"], pred["dev"])
                if key == "fp32"
                else stats["fp32"]["threshold"]
            )
            stats[key] = dict(
                bytes=files[key].stat().st_size,
                sha256=hashlib.sha256(files[key].read_bytes()).hexdigest(),
                threshold=t,
                dev=evaluate(parts["dev"], pred["dev"], t),
                test_all=evaluate(parts["test"], pred["test"], 0),
                test_gate=evaluate(parts["test"], pred["test"], t),
            )
        stats["test_argmax_changed_by_int8"] = sum(
            x.argmax() != y.argmax()
            for x, y in zip(
                predictions["fp32"]["test"], predictions["int8"]["test"], strict=True
            )
        ).item()
        stats["latency_ms_by_doc"] = timing(parts["test"], sessions)
        results["models"][name] = stats
        results["parameter_count"] = sum(p.numel() for p in model.parameters())
    results["latency_scope"] = (
        "Windows CPU, ORT single thread, 10 warmed interleaved repetitions per test diary with at least one baseline Qwen call. Computes all option features + inference. Excludes NER, E5, fallback Qwen, storage, evidence validation; no Android or end-to-end prediction."
    )
    (a.out / "result.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
