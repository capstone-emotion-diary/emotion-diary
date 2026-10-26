"""PC 시연 실행기. 직접 시작한 로컬 모델 프로세스를 종료한다."""

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from privmask.cli import output
from privmask.environment import runtime_info
from privmask.protocol import PrivacyError
from privmask.transport import NoRedirect

from .setup_local_model import MODELS, RELEASE, ROOT, sha256


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="모델 시작부터 JSON 시연과 종료까지 실행하는 PC 도구"
    )
    parser.add_argument("--size", choices=list(MODELS), default="1.7B")
    parser.add_argument(
        "--strategy", choices=["joint", "verified", "verified_all"], default="verified"
    )
    parser.add_argument(
        "--semantic",
        action="store_true",
        default=True,
        help="실제 E5 사용, 기본값이며 기존 실행 명령과 호환",
    )
    parser.add_argument(
        "--ner-dir",
        help="선택적 비교 경로: 탐지만 전용 NER로, 응답은 생성형 모델로 실행",
    )
    parser.add_argument("--ner-int8", action="store_true")
    parser.add_argument(
        "--assets-dir", default=str(ROOT), help="models와 vendor가 있는 디렉터리"
    )
    parser.add_argument("--out")
    parser.add_argument("--port", type=int, default=8086)
    parser.add_argument("--startup-timeout", type=float, default=90)
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535 or not 0 < args.startup_timeout <= 300:
        parser.error("포트 또는 시작 대기 시간이 올바르지 않습니다.")
    root = (
        Path(args.out).resolve()
        if args.out
        else ROOT
        / "runtime"
        / (
            "supervised-"
            + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
            + "-"
            + secrets.token_hex(2)
        )
    )
    process = None
    logfile = None
    created = False
    result = {
        "model_size": args.size,
        "detector_strategy": "token_classification" if args.ner_dir else args.strategy,
        "managed_model_role": "response_only"
        if args.ner_dir
        else "detector_and_response",
        "semantic": args.semantic,
        **runtime_info(),
    }
    try:
        root.mkdir(parents=True, exist_ok=False)
        created = True
        assets = Path(args.assets_dir).resolve()
        repository, revision, filename, digest = MODELS[args.size]
        binary = (
            assets
            / "vendor"
            / "llama.cpp"
            / RELEASE
            / ("llama-server.exe" if os.name == "nt" else "llama-server")
        )
        model = assets / "models" / filename
        if not binary.is_file() or not model.is_file():
            raise PrivacyError("model_or_runtime_missing")
        if sha256(model) != digest:
            raise PrivacyError("model_checksum_mismatch")
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", args.port))
            except OSError:
                raise PrivacyError("model_port_already_in_use") from None
        alias = model.stem
        logfile = (root / "model-server.local-only.log").open("w", encoding="utf-8")
        command = [
            str(binary),
            "-m",
            str(model),
            "--host",
            "127.0.0.1",
            "--port",
            str(args.port),
            "-c",
            "4096",
            "-t",
            "4",
            "--parallel",
            "1",
            "--jinja",
            "--alias",
            alias,
            "--log-verbosity",
            "1",
        ]
        started = time.perf_counter()
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            stdout=logfile,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect()
        )
        while True:
            if process.poll() is not None:
                raise PrivacyError("model_server_exited_during_startup")
            try:
                with opener.open(
                    f"http://127.0.0.1:{args.port}/health", timeout=1
                ) as response:
                    ready = response.status == 200
                if ready:
                    break
            except (OSError, PrivacyError):
                pass
            if time.perf_counter() - started > args.startup_timeout:
                raise PrivacyError("model_startup_timeout")
            time.sleep(0.2)
        result.update(
            model=repository,
            model_revision=revision,
            model_sha256=digest,
            runtime_release=RELEASE,
            startup_seconds=round(time.perf_counter() - started, 3),
        )
        command = [
            sys.executable,
            "-m",
            "scripts.demo",
            "--model-url",
            f"http://127.0.0.1:{args.port}/v1",
            "--model",
            alias,
            "--response-url",
            f"http://127.0.0.1:{args.port}/v1",
            "--response-model",
            alias,
            "--strategy",
            args.strategy,
            "--out",
            str(root / "demo"),
        ]
        if args.semantic:
            command += ["--e5-dir", str(assets / "models" / "multilingual-e5-small")]
        if args.ner_dir:
            command += ["--ner-dir", str(Path(args.ner_dir).resolve())]
            if args.ner_int8:
                command.append("--ner-int8")
        child = subprocess.run(
            command,
            cwd=ROOT,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            check=False,
        )
        report_path = root / "demo" / "report.json"
        report = (
            json.loads(report_path.read_text(encoding="utf-8"))
            if report_path.exists()
            else {}
        )
        result.update(
            status=report.get("status", "demo_process_failed"),
            demo_exit_code=child.returncode,
            detection_model=report.get("model"),
            candidate_reviews=sum(
                c.get("candidate_review") is not None for c in report.get("cases", [])
            ),
        )
        return 0 if result["status"] == "model_demo_completed" else 2
    except PrivacyError as exc:
        result.update(status="error", **exc.details())
        return 2
    except FileExistsError:
        result.update(status="error", error="output_directory_already_exists")
        return 2
    except OSError:
        result.update(status="error", error="local_process_or_file_failed")
        return 2
    finally:
        if process is not None:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            result["owned_model_process_stopped"] = process.poll() is not None
        if logfile:
            logfile.close()
        if created:
            output(result, root / "runner.json")
        output(result)


if __name__ == "__main__":
    raise SystemExit(main())
