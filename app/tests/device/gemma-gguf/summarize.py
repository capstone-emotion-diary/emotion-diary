"""Validate each Android base/LoRA trial against the production identity validator."""

import argparse
import hashlib
import json
import statistics
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nano"))
from score import score_report


def summarize(paths, fixtures, apk=None):
    sources = [case for file in fixtures for case in json.loads(file.read_bytes())]
    expected = {case["case"] for case in sources if case["format"] == "input"}
    reports = []
    metrics = {}
    for label, path in enumerate(paths):
        raw = json.loads(path.read_bytes())
        if raw.get("state") != "completed" or not raw.get("gpuWeightBytes"):
            raise ValueError("incomplete Android GPU run")
        for enabled in (False, True):
            rows = [r for r in raw["samples"] if r["adapter"] == enabled and not r["warmup"]]
            if {r["case"] for r in rows} != expected:
                raise ValueError("unexpected fixture coverage")
            graded = score_report(
                {"state": "completed", "samples": [
                    dict(r, repetition=r["pass"], format="original", totalJudgeMs=r["judgeMs"],
                         error={"type": r.get("error", "missing_model_response")})
                    for r in rows
                ]},
                sources,
            )["samples"]
            for row, grade in zip(rows, graded):
                row["validated"] = grade["validated"]
                row["goldExact"] = grade["goldExact"]
                row["finalPlanActions"] = grade.get("finalPlanActions")
                key = row["case"], enabled
                metrics.setdefault(key, []).append(row)
        reports.append({"launch": label + 1, "rawSha256": hashlib.sha256(path.read_bytes()).hexdigest(), **raw})
    summary = {}
    for (name, enabled), rows in metrics.items():
        summary.setdefault(name, {})["adapter" if enabled else "base"] = {
            "judgeMs": [r["judgeMs"] for r in rows],
            "medianJudgeMs": statistics.median(r["judgeMs"] for r in rows),
            "validated": sum(r["validated"] for r in rows),
            "exact": sum(r["goldExact"] for r in rows),
            "trials": len(rows),
            "prefillLogitFingerprints": sorted({r["prefillLogitFingerprint"] for r in rows if r.get("ok")}),
        }
    provenance = {
        "llamaCppRevision": "c49edf0963a76d5e78b2a7278c9bd5b71d26c84f",
        "baseSource": "https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf/tree/675cff42a74c774d6cb76f76d8eacb49b48c9b93",
        "adapterSource": "https://huggingface.co/hoin1218/gemma-4-e2b-korean-sft/tree/fe2f9628b30120b8cfd32c034212276da947961e",
        "inputSha256": {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in fixtures},
    }
    if apk:
        provenance["apkSha256"] = hashlib.sha256(apk.read_bytes()).hexdigest()
        with zipfile.ZipFile(apk) as archive:
            provenance["bundledSha256"] = {
                name: hashlib.sha256(archive.read(name)).hexdigest()
                for name in (
                    "lib/arm64-v8a/liblocal_identity.so",
                    "lib/arm64-v8a/libkorean_judge.so",
                    "assets/fixtures.json",
                    "assets/ko-lora.gguf",
                )
            }
    return {
        "provenance": provenance,
        "scope": "Four distinct synthetic diaries. The original-ID grammar and official HF tokens are shared between models. Device judge only, includes all prefill and decode time. Same GPU and same Q4_0 base; adapter rank 16 F16, scale 1.",
        "order": "One arithmetic warmup per variant per launch. Within each pass, alternate base/adapter order for each successive case, reversing the order on every subsequent pass.",
        "summary": summary,
        "launches": reports,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, action="append", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--apk", type=Path)
    p.add_argument("reports", type=Path, nargs="+")
    args = p.parse_args()
    args.out.write_text(
        json.dumps(summarize(args.reports, args.source, args.apk), indent=2, ensure_ascii=False) + "\n", "utf-8"
    )
