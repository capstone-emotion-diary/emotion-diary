"""합성 입력으로 실제 E5/Qwen 및 prepare 경로를 측정한다. Android 성능 수치가 아님."""

import argparse
import hashlib
import json
import math
import os
import platform
import statistics
import subprocess
import tempfile
import time
import urllib.request
import uuid
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from privacy_memory.semantic import E5Embedder
from privmask import link_wire
from privmask.link_wire import FORMATS, decode, encode
from privmask.linking import DEFAULT_LINK_FORMAT, ContextResolver, LocalLinkJudge
from privmask.local import LocalStore, MaskingEngine
from privmask.ner import NERDetector
from privmask.observations import observation_context
from privmask.protocol import PrivacyError, fingerprint
from privmask.retrieval import CandidateRetriever
from privmask.transport import post_json
from scripts.evaluate_linking import AnnotatedDetector
from scripts.gpu_pacing import (
    PACING_PERIOD_SECONDS,
    cuda_offload_evidence,
    request_pacing,
)
from scripts.model_profile import profile_request


def timing_summary(values):
    if not values:
        return {"count": 0, "p50_ms": None, "p95_ms": None}
    ordered = sorted(values)
    return {
        "count": len(values),
        "p50_ms": statistics.median(ordered),
        "p95_ms": ordered[math.ceil(len(values) * 0.95) - 1],
        "min_ms": ordered[0],
        "max_ms": ordered[-1],
    }


def system_info():
    result = {
        "architecture": platform.machine(),
        "platform": platform.platform(),
        "logical_cpus": os.cpu_count(),
    }
    for name, path in (
        ("cpu_quota", "/sys/fs/cgroup/cpu.max"),
        ("memory_limit_bytes", "/sys/fs/cgroup/memory.max"),
    ):
        try:
            result[name] = Path(path).read_text().strip()
        except OSError:
            result[name] = None
    try:
        result["cpu_model"] = next(
            line.split(":", 1)[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        )
    except (OSError, StopIteration):
        result["cpu_model"] = platform.processor()
    return result


class TimedJudge(LocalLinkJudge):
    def __init__(self, *args, request_timeout=300, **kwargs):
        super().__init__(*args, **kwargs)
        self.last_metrics = {}
        self.request_timeout = request_timeout
        self.request_scope = nullcontext

    def decide(self, bundle):
        trace = getattr(self, "trace", None)

        def span(name):
            return trace.span(name) if trace else nullcontext()

        with span("model_input_and_grammar"):
            system, prompt, grammar = encode(bundle, self.wire_format)
        with span("prompt_build"):
            body = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0,
                "max_tokens": self.max_tokens,
                "stream": False,
                "chat_template_kwargs": {"enable_thinking": False},
                "cache_prompt": False,
                "grammar": grammar,
            }
        with span("qwen_http"), self.request_scope():
            response = post_json(
                self.base_url + "/chat/completions",
                body,
                local_only=True,
                timeout=self.request_timeout,
            )
        with span("qwen_json_decode"):
            choice = response["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise PrivacyError("model_output_truncated")
            self.last_metrics = {
                "usage": response.get("usage", {}),
                "server_timings": response.get("timings", {}),
            }
            return decode(
                json.loads(choice["message"]["content"]), bundle, self.wire_format
            )


def run(args):
    report = {
        "version": 3,
        "status": "running",
        "system": system_info(),
        "source_revision": args.source_revision,
        "iterations": args.iterations,
        "warmups": args.warmups,
        "scope": f"Linux {args.device.upper()} model timings; not measured Android performance",
        "configuration": {
            "threads": args.threads,
            "device": args.device,
            "gpu_layers_requested": 999 if args.device == "cuda" else 0,
            "ubatch": args.ubatch,
            "gpu_request_pacing": {
                "duty_percent": args.gpu_duty_percent,
                "period_ms": int(PACING_PERIOD_SECONDS * 1000),
                "scope": "Every Qwen HTTP request, including first calls and warmups. Server startup is unpaced.",
                "method": "SIGSTOP/SIGCONT of child server below 100%. Kernels already submitted can finish; this is not a GPU utilization limit.",
            },
            "context": 4096,
            "batch": 256,
            "max_output_tokens": 768,
            "top_k": 5,
            "wire_format": args.wire_format,
            "detector": "provided_spans" if args.ner_dir is None else "ner_int8",
            "thinking": False,
            "prompt_cache": False,
            "benchmark_request_timeout_seconds": args.request_timeout,
            "budget_reference_seconds": 120,
        },
        "notes": [
            "First load/call in a fresh process; OS file cache is not cleared.",
            "E5 init includes file verification; server startup includes model/context/HTTP setup.",
            "Profiles time prepare/finalize/roundtrip/restore; detector mode is in configuration. RN/JNI and remote service are excluded.",
            "Profiles use fresh database copies outside the timer so finalized observations do not change later trials.",
            "Restore uses a synthetic echoed masked payload, not a generated remote server response.",
            "query_miss evicts query vectors before timing; existing candidate passage vectors remain cached.",
            "Profile components use exclusive time and sum to the request total; do not sum inclusive parent events.",
            "Synthetic workloads with five registered people; no phone speed conversion is applied.",
        ],
        "samples": [],
        "profiles": [],
        "profile_cache": args.profile_cache,
        "profile_only": args.profile_only,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)

    def save():
        args.out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def paced_request():
        return request_pacing(process, args.gpu_duty_percent)

    def measure(stage, action, model_metrics=False):
        started = time.perf_counter()
        value = action()
        sample = {
            "stage": stage,
            "milliseconds": (time.perf_counter() - started) * 1000,
        }
        if model_metrics:
            sample.update(judge.last_metrics)
        report["samples"].append(sample)
        save()
        return value

    process = None
    save()
    try:
        with args.gguf.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        manifest = json.loads(
            args.gguf.with_name(args.gguf.name + ".manifest.json").read_text()
        )
        if actual != manifest["sha256"]:
            raise ValueError("identity_model_checksum_mismatch")
        report["qwen_manifest"] = manifest
        with args.server.open("rb") as stream:
            report["server_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
        encoder = measure(
            "e5_initialization",
            lambda: E5Embedder(args.e5_dir, model_file="model.onnx"),
        )
        report["encoder_identity"] = encoder.identity
        base = f"http://127.0.0.1:{args.port}/v1"
        judge = TimedJudge(
            base,
            model_revision=actual,
            request_timeout=args.request_timeout,
            wire_format=args.wire_format,
        )
        report["judge_identity"] = judge.identity
        report["link_wire_sha256"] = hashlib.sha256(
            Path(link_wire.__file__).read_bytes()
        ).hexdigest()
        command = [
            str(args.server.resolve()),
            "-m",
            str(args.gguf.resolve()),
            "--alias",
            judge.model,
            "--host",
            "127.0.0.1",
            "--port",
            str(args.port),
            "-t",
            str(args.threads),
            "-tb",
            str(args.threads),
            "-c",
            "4096",
            "-b",
            "256",
            "-ub",
            str(args.ubatch),
            "-np",
            "1",
            "-ngl",
            str(report["configuration"]["gpu_layers_requested"]),
            "--no-warmup",
            "--no-cache-prompt",
            "--cache-ram",
            "0",
            "--no-webui",
            "--jinja",
        ]
        if args.device == "cuda":
            # This build omits device allocation details at the default log level.
            command.extend(["--device", "CUDA0", "--log-verbosity", "4"])
        report["server_command"] = command
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        # Refuse a pre-existing listener so the hash identifies the measured process.
        try:
            opener.open(f"http://127.0.0.1:{args.port}/health", timeout=1).close()
        except OSError:
            pass
        else:
            raise ValueError("benchmark_port_in_use")
        startup = time.perf_counter()
        log_path = args.out.with_suffix(".server.log")
        with log_path.open("w") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            deadline = time.monotonic() + 120
            while True:
                if process.poll() is not None:
                    raise RuntimeError("benchmark_server_start_failed")
                try:
                    with opener.open(
                        f"http://127.0.0.1:{args.port}/health", timeout=1
                    ) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise TimeoutError("benchmark_server_start_timeout")
                time.sleep(0.1)
            if args.device == "cuda":
                report["cuda_offload"] = cuda_offload_evidence(
                    log_path.read_text(encoding="utf-8", errors="replace")
                )
                judge.request_scope = paced_request
                save()
            report["samples"].append(
                {
                    "stage": "qwen_server_startup",
                    "milliseconds": (time.perf_counter() - startup) * 1000,
                }
            )
            input_text = "회사 동료 최은채와 오늘 점심을 먹었다"
            measure("e5_first_query", lambda: encoder.embed_query(input_text))
            for _ in range(args.warmups):
                encoder.embed_query(input_text)
                encoder.embed(input_text)
            for _ in range(max(10, args.iterations)):
                measure(
                    "e5_tokenize_warm",
                    lambda: encoder.tokenizer.encode("query: " + input_text),
                )
                measure("e5_query_warm", lambda: encoder.embed_query(input_text))
                measure("e5_passage_warm", lambda: encoder.embed(input_text))
            people = [
                ("최은채", "수영 코치"),
                ("강지후", "옆집 이웃"),
                ("오세린", "등산 친구"),
                ("임해솔", "연구실 선배"),
                ("한예린", "대학 친구"),
            ]
            retriever = CandidateRetriever(encoder, top_k=5)
            resolver = ContextResolver(retriever, judge)
            ner = (
                measure(
                    "ner_initialization",
                    lambda: NERDetector(args.ner_dir, quantized=True),
                )
                if args.ner_dir
                else None
            )
            first = True
            counts = (0, 1, 3) if args.profile_only else (1, 3)
            for count in counts:
                with tempfile.TemporaryDirectory() as temporary:
                    store = LocalStore(str(Path(temporary) / "benchmark.sqlite3"))
                    try:
                        for name, label in people:
                            stable_id = uuid.uuid5(
                                uuid.NAMESPACE_URL, "identity-benchmark/" + name
                            )
                            with patch(
                                "privmask.local.uuid.uuid4", return_value=stable_id
                            ):
                                store.register("benchmark", "PERSON", name, label)
                        text = (
                            "오늘 "
                            + ", ".join(
                                f"{label} {name}" for name, label in people[:count]
                            )
                            + "와 점심을 먹었다"
                        )
                        if not count:
                            text = "오늘은 비가 와서 집에서 책을 읽었다."
                        supplied = [
                            {"type": "PERSON", "surface": name}
                            for name, _ in people[:count]
                        ]
                        detector = ner or AnnotatedDetector(supplied)
                        mentions = detector.detect(text)
                        bundle = {"text": text, "mentions": []}
                        for mention in mentions:
                            found = retriever.search(
                                store, "benchmark", mention, text, "benchmark"
                            )
                            bundle["mentions"].append({**mention.to_dict(), **found})
                        candidates = {
                            m["mention_id"]: {
                                "candidates": m["candidates"],
                                "alias_overflow": m["alias_overflow"],
                            }
                            for m in bundle["mentions"]
                        }

                        def model_call():
                            result = judge.decide(bundle)
                            return ContextResolver._validate(
                                result, mentions, candidates, text
                            )

                        if not args.profile_only:
                            if first:
                                measure("qwen_first_call", model_call, True)
                                first = False
                            for _ in range(args.warmups):
                                model_call()
                            for _ in range(args.iterations):
                                measure(
                                    f"qwen_{count}_mentions_5_candidates_warm",
                                    model_call,
                                    True,
                                )
                        engine = MaskingEngine(store, "benchmark")
                        for iteration in range(args.warmups):
                            engine.prepare(
                                f"warm-{iteration}",
                                text,
                                detector,
                                resolver=resolver,
                                session_id="benchmark",
                            )
                        # Copy the same seed before each timed request. Finalize must not
                        # change profiles, IDs, cache state or prompt size in the next trial.
                        for iteration in range(args.iterations):
                            trial = LocalStore(
                                str(Path(temporary) / f"trial-{iteration}.sqlite3")
                            )
                            try:
                                store.db.backup(trial.db)
                                if args.profile_cache == "query_miss":
                                    for mention in mentions:
                                        query = f"이름: {mention.surface}. 문맥: {observation_context(text, mention.start, mention.end)}"
                                        key = fingerprint(
                                            ["benchmark", encoder.identity, True, query]
                                        )
                                        trial.db.execute(
                                            "DELETE FROM link_vectors WHERE scope=? AND cache_key=?",
                                            ("benchmark", key),
                                        )
                                trial_engine = MaskingEngine(trial, "benchmark")
                                judge.last_metrics = {}
                                profile = profile_request(
                                    trial,
                                    encoder,
                                    retriever,
                                    resolver,
                                    judge,
                                    trial_engine,
                                    detector,
                                    text,
                                    f"profile-{iteration}",
                                    expected_ids=[
                                        (
                                            name,
                                            uuid.uuid5(
                                                uuid.NAMESPACE_URL,
                                                "identity-benchmark/" + name,
                                            ).hex,
                                        )
                                        for name, _ in people[:count]
                                    ],
                                )
                                profile.update(
                                    mention_count=count,
                                    iteration=iteration,
                                    cache_mode=args.profile_cache,
                                    usage=judge.last_metrics.get("usage", {}),
                                    over_120s_reference=any(
                                        event["name"] == "qwen_http"
                                        and event["inclusive_ms"] > 120000
                                        for event in profile["events"]
                                    ),
                                )
                                report["profiles"].append(profile)
                                report["samples"].append(
                                    {
                                        "stage": f"prepare_{count}_mentions_5_candidates_{args.profile_cache}",
                                        "milliseconds": profile["prepare_ms"],
                                        **judge.last_metrics,
                                        "pending_mentions": profile["pending_mentions"],
                                    }
                                )
                                save()
                            finally:
                                trial.close()
                    finally:
                        store.close()
        stages = {sample["stage"] for sample in report["samples"]}
        report["timings"] = {
            stage: timing_summary(
                [r["milliseconds"] for r in report["samples"] if r["stage"] == stage]
            )
            for stage in sorted(stages)
        }
        report["profile_timings"] = {}
        for count in counts:
            profiles = [p for p in report["profiles"] if p["mention_count"] == count]
            names = {row["name"] for p in profiles for row in p["components"]}
            report["profile_timings"][str(count)] = {
                "total": timing_summary([p["total_ms"] for p in profiles]),
                "ready": timing_summary(
                    [p["ready_ms"] for p in profiles if p["ready_ms"] is not None]
                ),
                "held": timing_summary(
                    [p["held_ms"] for p in profiles if p["held_ms"] is not None]
                ),
                "correct_links": sum(p["correct_links"] for p in profiles),
                "components": {
                    name: timing_summary(
                        [
                            row["milliseconds"]
                            for p in profiles
                            for row in p["components"]
                            if row["name"] == name
                        ]
                    )
                    for name in sorted(names)
                },
                "finalized_count": sum(p["finalized"] for p in profiles),
                "note": "Per-component medians are independent and need not sum to median total. Use a per-request components ledger for additive percentages.",
            }
        peak = Path("/sys/fs/cgroup/memory.peak")
        if peak.is_file():
            report["cgroup_peak_bytes"] = int(peak.read_text().strip())
        report["status"] = "completed"
    except Exception as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        if process is not None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        save()
    print(
        json.dumps(
            {
                "status": report["status"],
                "report": str(args.out),
                "timings": report["timings"],
            }
        )
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--ubatch", type=int, default=256)
    parser.add_argument(
        "--gpu-duty-percent",
        type=int,
        default=100,
        help="Allow the child to submit work for this percent of each 100 ms window on all CUDA inference requests (Linux).",
    )
    parser.add_argument("--wire-format", choices=FORMATS, default=DEFAULT_LINK_FORMAT)
    parser.add_argument(
        "--server", type=Path, default=Path("/opt/llama/bin/llama-server")
    )
    parser.add_argument("--gguf", type=Path, required=True)
    parser.add_argument("--e5-dir", type=Path, required=True)
    parser.add_argument(
        "--ner-dir",
        type=Path,
        help="Use the verified Korean INT8 NER and include detection in request latency.",
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--iterations", type=int, choices=range(1, 11), default=5)
    parser.add_argument("--warmups", type=int, choices=range(1, 4), default=1)
    parser.add_argument("--port", type=int, default=18081)
    parser.add_argument("--source-revision", default="working-tree")
    parser.add_argument(
        "--profile-only",
        action="store_true",
        help="Skip separate direct-LLM trials; measure the actual request stages",
    )
    parser.add_argument(
        "--profile-cache", choices=["query_miss", "warm"], default="query_miss"
    )
    parser.add_argument(
        "--request-timeout",
        type=int,
        default=300,
        help="Benchmark HTTP deadline in seconds; production/native deadlines are unchanged",
    )
    args = parser.parse_args()
    if args.threads < 1 or not 1 <= args.ubatch <= 256:
        parser.error("threads must be positive and ubatch must be 1..256")
    if not 1 <= args.gpu_duty_percent <= 100:
        parser.error("GPU duty percent must be 1..100")
    if args.gpu_duty_percent != 100 and (args.device != "cuda" or os.name != "posix"):
        parser.error("paced GPU requests require --device cuda on POSIX")
    if not 1024 <= args.port <= 65535:
        parser.error("port must be 1024..65535")
    if not 30 <= args.request_timeout <= 600:
        parser.error("request timeout must be 30..600 seconds")
    run(args)


if __name__ == "__main__":
    main()
