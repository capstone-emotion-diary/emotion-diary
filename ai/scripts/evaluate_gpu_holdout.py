"""Evaluate fixed synthetic identity cases on one paced local CUDA llama-server."""

import argparse
import hashlib
import json
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from privacy_memory.semantic import E5Embedder
from privmask.cli import output
from privmask.link_wire import FORMATS
from privmask.linking import ContextResolver, LocalLinkJudge
from privmask.retrieval import CandidateRetriever
from scripts.evaluate_linking import evaluate
from scripts.gpu_pacing import (
    PACING_PERIOD_SECONDS,
    cuda_offload_evidence,
    request_pacing,
)
from scripts.setup_model_benchmark import REFERENCE_Q4_SHA


class PacedJudge(LocalLinkJudge):
    def __init__(self, process, url, digest, mode):
        super().__init__(url, model_revision=digest, wire_format=mode)
        self.process = process

    def decide(self, bundle):
        with request_pacing(self.process, 25):
            return super().decide(bundle)


def wait_for_server(process, url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + 120
    while process.poll() is None and time.monotonic() < deadline:
        try:
            with opener.open(url + "/health", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.25)
    raise RuntimeError("isolated CUDA server failed to become ready")


def add_cuda_runtime_args(parser):
    parser.add_argument("--threads", type=int, choices=(1, 2), default=1)
    parser.add_argument("--ubatch", type=int, choices=(32, 256), default=32)


def cuda_runtime_settings(args):
    settings = {
        "threads": getattr(args, "threads", 1),
        "ubatch": getattr(args, "ubatch", 32),
    }
    for key, filename in (
        ("cpu_quota", "cpu.max"),
        ("memory_limit_bytes", "memory.max"),
    ):
        path = Path("/sys/fs/cgroup") / filename
        settings[key] = path.read_text().strip() if path.is_file() else None
    return settings


def cuda_command(args, *, alias="Qwen3-1.7B-Q4_K_M"):
    return [
        str(args.server.resolve()),
        "-m",
        str(args.gguf.resolve()),
        "--alias",
        alias,
        "--host",
        "127.0.0.1",
        "--port",
        str(args.port),
        "--device",
        "CUDA0",
        "-ngl",
        "999",
        "-t",
        str(getattr(args, "threads", 1)),
        "-tb",
        str(getattr(args, "threads", 1)),
        "-c",
        "4096",
        "-b",
        "256",
        "-ub",
        str(getattr(args, "ubatch", 32)),
        "-np",
        "1",
        "-lv",
        "5",
        "--no-warmup",
        "--no-cache-prompt",
        "--cache-ram",
        "0",
        "--no-webui",
        "--jinja",
    ]


def run(args):
    cases_bytes = args.cases.read_bytes()
    cases = json.loads(cases_bytes)
    ids = [c["id"] for c in cases]
    if len(ids) != 12 or len(set(ids)) != 12:
        raise ValueError("expected 12 distinct holdout cases")
    with args.gguf.open("rb") as weights:
        digest = hashlib.file_digest(weights, "sha256").hexdigest()
    if digest != REFERENCE_Q4_SHA:
        raise ValueError("unexpected Qwen weights for this comparison")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", args.port))
    url = f"http://127.0.0.1:{args.port}"
    command = cuda_command(args)
    args.out.mkdir(parents=True, exist_ok=True)
    prefix = "gpu-holdout-" + "-".join(args.formats)
    log_path = args.out / (prefix + ".server.log")
    meta_path = args.out / (prefix + ".meta.json")
    embedder = E5Embedder(args.e5_dir, model_file="model.onnx")
    retriever = CandidateRetriever(embedder, 5)
    meta = {
        "status": "starting",
        "command": command,
        "runtime_settings": cuda_runtime_settings(args),
        "requested_formats": args.formats,
        "completed_formats": [],
        "duty_cycle_percent": 25,
        "period_seconds": PACING_PERIOD_SECONDS,
        "cases_sha256": hashlib.sha256(cases_bytes).hexdigest(),
        "cases": ids,
        "model_sha256": digest,
        "encoder_identity": embedder.identity,
    }
    output(meta, meta_path)
    with log_path.open("w") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            wait_for_server(process, url)
            meta["cuda_offload"] = cuda_offload_evidence(
                log_path.read_text(errors="replace")
            )
            meta["status"] = "evaluating"
            output(meta, meta_path)
            for mode in args.formats:
                judge = PacedJudge(process, url + "/v1", digest, mode)
                result = evaluate(
                    cases, ContextResolver(retriever, judge), include_traces=True
                )
                result.update(
                    wire_format=mode,
                    model_revision=digest,
                    encoder_identity=embedder.identity,
                )
                output(result, args.out / f"holdout-{mode}.json")
                meta["completed_formats"].append(mode)
                output(meta, meta_path)
                print(
                    f"{mode}: {result['correct']}/{result['total']}, {result['errors']} errors",
                    flush=True,
                )
            meta["status"] = "complete"
        except BaseException as exc:
            meta.update(status="failed", error=type(exc).__name__)
            raise
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGCONT)
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            output(meta, meta_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_cuda_runtime_args(parser)
    parser.add_argument(
        "--server", type=Path, default=Path("/opt/llama/bin/llama-server")
    )
    parser.add_argument(
        "--gguf", type=Path, default=Path("/models/Qwen3-1.7B-Q4_K_M.gguf")
    )
    parser.add_argument(
        "--e5-dir", type=Path, default=Path("/models/multilingual-e5-small-portable")
    )
    parser.add_argument(
        "--cases", type=Path, default=Path("evaluation/linking-holdout-cases.json")
    )
    parser.add_argument("--out", type=Path, default=Path("/out"))
    parser.add_argument("--port", type=int, default=8081)
    parser.add_argument(
        "--formats", nargs="+", choices=FORMATS, default=["legacy", "compact"]
    )
    args = parser.parse_args()
    if len(set(args.formats)) != len(args.formats):
        parser.error("each format must be requested once")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    run(args)


if __name__ == "__main__":
    main()
