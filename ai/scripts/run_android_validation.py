"""ADB로 설치된 ARM64 테스트 APK에 합성 모델 자산을 배치하고 실제 검사를 실행한다."""

import argparse
import json
import re
import shlex
import subprocess
import uuid
from pathlib import Path

from scripts.export_android_models import digest

TEST_CLASS = "expo.modules.localidentity.IdentityRuntimeTest"


def instrumentation_passed(output, count):
    return re.search(
        rf"^OK \({count} tests?\)\s*$", output, re.MULTILINE
    ) is not None and not any(
        marker in output
        for marker in ("FAILURES!!!", "INSTRUMENTATION_FAILED", "Process crashed.")
    )


def qwen_placement(output):
    marker = "IDENTITY_QWEN_PLACEMENT="
    for line in output.splitlines():
        if marker in line:
            try:
                record = json.loads(line.partition(marker)[2].strip())
            except ValueError:
                continue
            if isinstance(record, dict):
                return record
    return None


def verified_vulkan(placement):
    return (
        bool(placement)
        and placement.get("backend") == "vulkan"
        and isinstance(placement.get("device"), str)
        and bool(placement["device"].strip())
        and type(placement.get("gpuModelBytes")) is int
        and placement["gpuModelBytes"] > 0
    )


def _stage_file(adb, package, source, sha256):
    # The caller supplies only fixed fixture filenames and locally verified digests.
    target = f"files/identity-models/{source.name}"
    partial = f"{target}.{uuid.uuid4().hex}.part"
    script = (
        f"trap 'rm -f {partial}' EXIT; "
        f"cat > {partial} && "
        f"echo '{sha256}  {partial}' | sha256sum -c - && "
        f"mv -f {partial} {target}"
    )
    remote = shlex.join(["run-as", package, "sh", "-c", script])
    # A non-PTY shell streams binary stdin and propagates the remote command's status.
    with source.open("rb") as stream:
        subprocess.run(
            [*adb, "shell", "-T", remote],
            stdin=stream,
            capture_output=True,
            check=True,
            timeout=600,
        )


def run(args):
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"status": "running", "phases": []}), encoding="utf-8"
    )
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]+", args.package):
        raise ValueError("invalid_android_package")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]+/[A-Za-z][A-Za-z0-9_.]+", args.runner):
        raise ValueError("invalid_instrumentation_runner")
    adb = [args.adb, *(["-s", args.serial] if args.serial else [])]

    def command(*parts, timeout=60):
        return subprocess.run(
            [*adb, *parts],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            timeout=timeout,
        ).stdout.strip()

    serial = command("get-serialno")
    abis = command("shell", "getprop", "ro.product.cpu.abilist")
    if "arm64-v8a" not in abis.split(","):
        raise ValueError("arm64_android_device_required")
    installed = command("shell", "pm", "list", "instrumentation")
    expected_runner = f"instrumentation:{args.runner} (target={args.package})"
    if expected_runner not in installed.splitlines():
        raise ValueError("instrumentation_target_mismatch")
    fixture_path = args.models_dir / "device-parity.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    names = {"e5.onnx", "e5-normalizer.model", "e5-tokenizer.model", "qwen.gguf"}
    if set(fixture["files"]) != names or len(fixture["cases"]) != 16:
        raise ValueError("invalid_device_fixture")
    for name in names:
        if digest(args.models_dir / name) != fixture["files"][name]:
            raise ValueError("android_model_checksum_mismatch")
    command("shell", "run-as", args.package, "mkdir", "-p", "files/identity-models")
    for name in sorted(names):
        _stage_file(adb, args.package, args.models_dir / name, fixture["files"][name])
    _stage_file(adb, args.package, fixture_path, digest(fixture_path))
    scope = "device-process-" + uuid.uuid4().hex
    report = {
        "status": "running",
        "serial": serial,
        "abis": abis,
        "sdk": command("shell", "getprop", "ro.build.version.sdk"),
        "emulator": command("shell", "getprop", "ro.kernel.qemu") == "1",
        "vulkan_required": args.require_vulkan,
        "files": fixture["files"],
        "phases": [],
        "note": "Native instrumentation only; not React Native bridge or thermal/latency certification",
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    for phase, selection, count in (
        ("write", TEST_CLASS, 5),
        ("read", TEST_CLASS + "#sqlitePersistsAcrossInstrumentationProcesses", 1),
    ):
        command("shell", "am", "force-stop", args.package)
        try:
            output = command(
                "shell",
                "am",
                "instrument",
                "-w",
                "-r",
                "-e",
                "class",
                selection,
                "-e",
                "persistenceScope",
                scope,
                "-e",
                "persistencePhase",
                phase,
                "-e",
                "requireVulkan",
                "true" if args.require_vulkan else "false",
                args.runner,
                timeout=1200,
            )
            passed = instrumentation_passed(output, count)
            if phase == "write":
                report["qwen_placement"] = qwen_placement(output)
                if args.require_vulkan:
                    passed = passed and verified_vulkan(report["qwen_placement"])
        except (subprocess.SubprocessError, OSError) as error:
            output, passed = str(error), False
        report["phases"].append({"phase": phase, "passed": passed, "output": output})
        report["status"] = (
            "passed"
            if passed and phase == "read"
            else "running"
            if passed
            else "failed"
        )
        args.out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if not passed:
            raise RuntimeError("android_instrumentation_failed_see_report")
    print(json.dumps({"status": report["status"], "report": str(args.out)}))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial")
    parser.add_argument(
        "--require-vulkan",
        action="store_true",
        help="Qwen이 실제 Vulkan GPU에 모델을 올려야 기기 검사를 통과합니다.",
    )
    parser.add_argument(
        "--package", required=True, help="pm list instrumentation의 target"
    )
    parser.add_argument(
        "--runner", required=True, help="pm list instrumentation의 package/runner"
    )
    parser.add_argument("--models-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        run(args)
    except Exception as error:
        if args.out.is_file():
            report = json.loads(args.out.read_text(encoding="utf-8"))
            report.update(status="failed", error=str(error))
            args.out.write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        raise


if __name__ == "__main__":
    main()
