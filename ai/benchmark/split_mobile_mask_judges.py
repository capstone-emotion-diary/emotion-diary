"""Run a local model on frozen, verified candidate bundles, then validate issued tokens with the server unloaded."""

import argparse
import gzip
import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from privmask.cli import output
from privmask.linking import LocalLinkJudge
from privmask.protocol import PrivacyError, fingerprint

SUITE_SHA = "a5fd94b0b25134e8f294d5aaa9c31c969de320eb528e220f8a728ce33e1b9666"


def hash_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def hash_bundle(bundle):
    return hashlib.sha256(
        json.dumps(bundle, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def run_model(a, rows):
    from benchmark.gemma_mobile_link_judge import MODEL_SHA, GemmaMobileLinkJudge
    from benchmark.student_identity_data import TEACHER_SHA
    from scripts.evaluate_gpu_holdout import cuda_command, wait_for_server
    from scripts.gpu_pacing import cuda_offload_evidence

    target = MODEL_SHA if a.family == "gemma" else TEACHER_SHA
    if hash_file(a.gguf) != target:
        raise ValueError("unexpected model")
    if bool(a.lora) != bool(a.lora_sha) or (
        a.lora and (a.family != "gemma" or hash_file(a.lora) != a.lora_sha)
    ):
        raise ValueError("unverified LoRA")
    a.threads, a.ubatch = 2, 256
    alias = a.gguf.stem
    command = cuda_command(a, alias=alias) + ["--fit", "off", "--lazy-mode", "on"]
    if a.lora:
        command.extend(["--lora", str(a.lora.resolve())])
    url = f"http://127.0.0.1:{a.port}"
    judge = (
        GemmaMobileLinkJudge(
            url + "/v1",
            alias,
            token_dir=a.tokenizer,
            model_revision=target,
            wire_format="input",
            reference_ids=json.loads(a.references.read_bytes()),
        )
        if a.family == "gemma"
        else LocalLinkJudge(
            url + "/v1", alias, model_revision=target, wire_format="input"
        )
    )
    identity = fingerprint([judge.identity, a.lora_sha])
    cache = a.out / "inferences.jsonl"
    done = (
        {r["id"]: r for r in map(json.loads, cache.read_bytes().splitlines())}
        if cache.exists()
        else {}
    )
    if any(
        r["identity"] != identity or r["bundle_hash"] != rows[cid]["bundle_hash"]
        for cid, r in done.items()
    ):
        raise ValueError("resume signature mismatch")
    logfile = a.out / f"server-{len(done):02}.log"
    with (
        logfile.open("w", encoding="utf8") as log,
        cache.open("a", encoding="utf8") as records,
    ):
        proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            wait_for_server(proc, url)
            evidence = cuda_offload_evidence(
                logfile.read_text(encoding="utf8", errors="replace")
            )
            probe = judge.probe() if a.family == "gemma" else None
            if a.lora:
                from urllib.request import urlopen

                with urlopen(url + "/lora-adapters", timeout=5) as response:
                    adapters = json.load(response)
                if (
                    len(adapters) != 1
                    or float(adapters[0]["scale"]) != 1
                    or Path(adapters[0]["path"]).name != a.lora.name
                ):
                    raise ValueError("LoRA is not active at scale 1")
            else:
                adapters = []
            # Stable development example outside the 24 evaluated documents.
            raw = json.loads(gzip.decompress(a.bundles.read_bytes()))
            warm = next(
                r
                for r in raw
                if r["suite"] == "confirmation-diary-120-v1"
                and len(r["bundle"]["mentions"]) == 1
            )
            try:
                judge.decide(warm["bundle"])
            except PrivacyError as error:
                if error.code in (
                    "http_error",
                    "local_inference_failed",
                    "invalid_http_json",
                ):
                    raise
            output(
                dict(
                    scope="model-stage only, ordinary desktop",
                    model=target,
                    lora=a.lora_sha,
                    active_adapters=adapters,
                    command=command,
                    device=evidence,
                    probe=probe,
                    warm_id=warm["case"]["id"],
                    resumed=len(done),
                ),
                a.out / f"setup-{len(done):02}.json",
            )
            for cid, r in rows.items():
                if cid in done:
                    continue
                rec = dict(id=cid, bundle_hash=r["bundle_hash"], identity=identity)
                before = time.perf_counter()
                try:
                    rec["answer"] = judge.decide(r["bundle"])
                except PrivacyError as error:
                    rec["error"] = error.details()
                rec["judge_ms"] = round((time.perf_counter() - before) * 1000, 3)
                records.write(json.dumps(rec, ensure_ascii=False) + "\n")
                records.flush()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


class RecordedJudge:
    def __init__(self, record):
        self.record = record
        self.identity = record["identity"] if record else "not-called"

    def decide(self, bundle):
        r = self.record
        if r is None or r["bundle_hash"] != hash_bundle(bundle):
            raise ValueError("live upstream inputs differ from measured model request")
        if "answer" in r:
            return r["answer"]
        e = r["error"]
        raise PrivacyError(
            e["error"], stage=e.get("stage"), remote_code=e.get("remote_error")
        )


def verify_outputs(a, rows, cases):
    from statistics import median

    from benchmark.compare_masking_paths import quality
    from benchmark.confirmation_sampler_parity import policy_outcomes
    from privacy_memory.semantic import E5Embedder
    from privmask.detectors import build_detector
    from privmask.local import LocalStore
    from privmask.retrieval import CandidateRetriever
    from scripts.evaluate_diary_pipelines import evaluate_case
    from scripts.score_diary_records import rescore

    records = {
        r["id"]: r
        for r in map(json.loads, (a.out / "inferences.jsonl").read_bytes().splitlines())
    }
    if set(records) != set(rows):
        raise ValueError("incomplete measurements")
    detector = build_detector("combined", ner_directory=a.ner)
    retriever = CandidateRetriever(E5Embedder(a.e5, model_file="model.onnx"), 5)
    results = []
    for case in cases:
        rec = records.get(case["id"])
        with tempfile.TemporaryDirectory() as temp:
            db = LocalStore(str(Path(temp) / "case.sqlite3"))
            try:
                row = evaluate_case(
                    case,
                    db,
                    detector,
                    retriever,
                    RecordedJudge(rec),
                    collision_review=True,
                    early_collision_review=True,
                )
            finally:
                db.close()
        if row["judge_calls"] != int(rec is not None) or policy_outcomes(
            row
        ) != policy_outcomes(rescore(case, row)):
            raise ValueError("mismatched call count or independent token rescore")
        if rec:
            row["measured_judge_ms"] = rec["judge_ms"]
        for name in (
            "judge_ms",
            "ready_ms",
            "held_ms",
            "prepare_ms",
            "finalize_ms",
            "total_ms",
            "restore_ms",
            "detector_ms",
        ):
            row.pop(name, None)
        results.append(row)
    output(
        dict(
            scope="Synthetic independent 24. Model called separately on 19 verifiably identical real production NER/E5 bundles; same model responses then fed through real registered profiles, evidence validation, masking and local restoration. Warm model-stage wall times exclude detection, E5, and local finalization. No end-to-end latency is estimated.",
            quality=quality(results),
            median_judge_ms=median(r["judge_ms"] for r in records.values()),
            rows=results,
            provenance={
                p.name: json.loads(p.read_bytes())
                for p in sorted(a.out.glob("setup-*.json"))
            },
        ),
        a.out / "result.json",
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("stage", choices=("references", "infer", "score"))
    ap.add_argument("--family", choices=("gemma", "qwen"), required=True)
    ap.add_argument(
        "--bundles",
        type=Path,
        default=Path("evaluation/pipeline-selection/identity-student/bundles.json.gz"),
    )
    ap.add_argument(
        "--suite",
        type=Path,
        default=Path("evaluation/pipeline-selection/staged-independent-24-v1.json"),
    )
    ap.add_argument("--port", type=int, default=29743)
    for name in (
        "out",
        "server",
        "gguf",
        "tokenizer",
        "ner",
        "e5",
        "lora",
        "references",
    ):
        ap.add_argument("--" + name, type=Path, required=name == "out")
    ap.add_argument("--lora-sha")
    a = ap.parse_args()
    if os.name == "nt":
        os.environ.setdefault("PYTHONUTF8", "1")
    a.out.mkdir(parents=True, exist_ok=True)
    data = a.suite.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != SUITE_SHA:
        raise ValueError("unknown suite")
    rows = {
        r["case"]["id"]: r
        for r in json.loads(gzip.decompress(a.bundles.read_bytes()))
        if r["suite"] == a.suite.stem
    }
    if len(rows) != 19 or any(
        r["bundle_hash"] != hash_bundle(r["bundle"]) for r in rows.values()
    ):
        raise ValueError("unexpected frozen inputs")
    if a.stage == "references":
        from tokenizers import Tokenizer

        from benchmark.gemma_mobile_link_judge import TOKENIZER_SHA, render
        from privmask.link_wire import encode

        if hash_file(a.tokenizer / "tokenizer.json") != TOKENIZER_SHA:
            raise ValueError("unexpected reference tokenizer")
        tok = Tokenizer.from_file(str(a.tokenizer / "tokenizer.json"))
        raw = json.loads(gzip.decompress(a.bundles.read_bytes()))
        warm = next(
            r
            for r in raw
            if r["suite"] == "confirmation-diary-120-v1"
            and len(r["bundle"]["mentions"]) == 1
        )
        digests = {}
        for row in (warm, *rows.values()):
            system, user, _ = encode(row["bundle"], "input")
            text = render(system.replace(" /no_think", ""), user)
            ids = tok.encode(text, add_special_tokens=False).ids
            digests[hashlib.sha256(text.encode()).hexdigest()] = fingerprint(ids)
        output(digests, a.out / "official-id-digests.json")
    elif a.stage == "infer":
        run_model(a, rows)
    else:
        verify_outputs(a, rows, json.loads(data))


if __name__ == "__main__":
    main()
