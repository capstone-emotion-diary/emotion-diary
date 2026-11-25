"""Measure synthetic diary preparation in the dedicated S26 Expo benchmark APK."""

import argparse
import json
import math
import re
import shlex
import subprocess
import time
import uuid
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from zipfile import ZipFile

from scripts.s26_rtl_models import stage_rtl

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "com.capstone.emotiondiary.benchmark"
PORT = 18764
QWEN_SHA = "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5"
E5 = ("e5.onnx", "e5-tokenizer.model", "e5-normalizer.model")
FIXTURES = ROOT / "app/tests/fixtures/device-generalization-cases.json"
GENERALIZATION = (
    ROOT
    / "app/modules/local-identity/android/src/main/assets/generalization-assets.json"
)


def digest(path):
    with path.open("rb") as stream:
        checksum = sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def checked(path, expected):
    if not re.fullmatch("[0-9a-f]{64}", expected) or digest(path) != expected:
        raise ValueError(f"Unexpected model contents: {path.name}")
    return path


def assets(args):
    manifest = json.loads((args.e5 / "manifest.json").read_text("utf-8"))["files"]
    hashes = {key: manifest[key] for key in E5}
    identity = [(checked(args.e5 / key, hashes[key]), key, hashes[key]) for key in E5]
    identity.append((checked(args.qwen, QWEN_SHA), "qwen.gguf", QWEN_SHA))
    files = [("identity-models", *row) for row in identity]
    if not args.mask_only:
        if not args.generalization:
            raise ValueError(
                "Supply --generalization for classifier and Cleaner measurements"
            )
        for key, sha in json.loads(GENERALIZATION.read_text("utf-8"))["files"].items():
            files.append(
                (
                    "generalization-models",
                    checked(args.generalization / key, sha),
                    key,
                    sha,
                )
            )
    return files, {
        "qwenFilename": "qwen.gguf",
        "qwenSha256": QWEN_SHA,
        "embeddingHashes": hashes,
    }


def stage(adb, group, path, name, sha):
    # All destination filenames are constants from the checked-in model manifests.
    target = f"files/{group}/{name}"

    def shell(cmd):
        return shlex.join(["run-as", PACKAGE, "sh", "-c", cmd])

    hit = subprocess.run(
        [*adb, "shell", shell(f"test -f {target} && sha256sum {target}")],
        capture_output=True,
        text=True,
        timeout=180,
    )
    if hit.returncode == 0 and hit.stdout.split()[0] == sha:
        return
    temp = target + "." + uuid.uuid4().hex + ".part"
    command = (
        f"set -e; mkdir -p files/{group}; trap 'rm -f {temp}' EXIT; cat > {temp}; "
        f"echo '{sha}  {temp}' | sha256sum -c -; mv -f {temp} {target}"
    )
    print("Installing model", name, flush=True)
    with path.open("rb") as stream:
        subprocess.run(
            [*adb, "shell", "-T", shell(command)],
            stdin=stream,
            check=True,
            timeout=3600,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--qwen", type=Path, required=True)
    parser.add_argument("--e5", type=Path, required=True)
    parser.add_argument("--generalization", type=Path)
    parser.add_argument("--mask-only", action="store_true")
    parser.add_argument(
        "--rtl",
        action="store_true",
        help="Install benchmark fixtures through the Samsung RTL bridge",
    )
    parser.add_argument(
        "--openssl", default="openssl", help="OpenSSL executable for --rtl"
    )
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--warm-runs", type=int, default=3, choices=range(1, 11))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    fixtures = {f["id"]: f for f in json.loads(FIXTURES.read_text("utf-8"))}
    cases = args.cases or list(fixtures)
    if len(set(cases)) != len(cases) or not set(cases) <= fixtures.keys():
        parser.error("Select distinct IDs from device-generalization-cases.json")
    modes = ["mask-only"] if args.mask_only else ["mask-only", "generalize"]
    files, options = assets(args)
    with ZipFile(args.apk) as package:
        for file in (
            "assets/index.android.bundle",
            "lib/arm64-v8a/liblocal_identity.so",
        ):
            if package.getinfo(file).file_size == 0:
                raise ValueError(f"APK missing {file}")
    adb = [args.adb, "-s", args.serial]

    def command(*parts, timeout=180):
        return subprocess.check_output(
            [*adb, *parts], text=True, encoding="utf-8", timeout=timeout
        ).strip()

    device = command("shell", "getprop", "ro.product.model")
    if (
        not re.fullmatch(r"SM-S942[A-Z0-9/]+", device)
        or command("shell", "getprop", "ro.kernel.qemu") == "1"
    ):
        raise ValueError(f"Select a physical Galaxy S26, got {device!r}")
    expected = {
        (cid, mode, n)
        for cid in cases
        for mode in modes
        for n in range(args.warm_runs + 1)
    }
    received = set()
    configured = False
    config = {
        "cases": cases,
        "modes": modes,
        "warmRuns": args.warm_runs,
        "options": options,
    }
    report = {
        "status": "running",
        "device": device,
        "firmware": command("shell", "getprop", "ro.build.fingerprint"),
        "apkSha256": digest(args.apk),
        "config": config,
        "manifestIdentity": json.loads(GENERALIZATION.read_text("utf-8"))["identity"],
        "modelDigests": {name: sha for _, _, name, sha in files},
        "scope": "Fresh SQLite scope per sample; native model unload before iteration 0, OS cache retained. "
        "Time spans raw prepare to validated turn entering the outgoing transport, excluding network. "
        "Synthetic text; semantic assessment requires review against each expected fact.",
        "samples": [],
    }

    def save():
        summaries = {}
        for mode in modes:
            measured = [r for r in report["samples"] if r["mode"] == mode]
            ready = [r for r in measured if r["status"] == "ready"]
            summaries[mode] = {
                "ready": len(ready),
                "blocked": len(measured) - len(ready),
                "classifierCalls": sum(len(r["classify"]) for r in measured),
                "cleanerCalls": sum(len(r["cleanMs"]) for r in measured),
                "changedReady": sum(r["masked"] != r["outgoing"] for r in ready),
            }
        report["summary"] = summaries
        temporary = args.out.with_suffix(args.out.suffix + ".part")
        temporary.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf-8"
        )
        temporary.replace(args.out)

    class Receiver(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, value):
            data = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            nonlocal configured
            if self.path == "/config":
                configured = True
            self.reply(
                200 if self.path == "/config" else 404,
                config if self.path == "/config" else {},
            )

        def do_POST(self):  # noqa: N802
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= 128000:
                    raise ValueError("Invalid report length")
                row = json.loads(self.rfile.read(n))
                if self.path == "/sample":
                    key = (row["caseId"], row["mode"], row["iteration"])
                    if (
                        key not in expected
                        or key in received
                        or row["source"] != fixtures[key[0]]["text"]
                    ):
                        raise ValueError(
                            "Unexpected, stale, or duplicate device sample"
                        )
                    if row["status"] == "ready":
                        if (
                            not isinstance(row["outgoing"], str)
                            or not row["outgoing"]
                            or not math.isfinite(row["readyMs"])
                            or row["readyMs"] < 0
                        ):
                            raise ValueError("Incomplete ready sample")
                    elif row["status"] != "blocked" or not row["error"]:
                        raise ValueError("Invalid device status")
                    received.add(key)
                    report["samples"].append(row)
                    print(key, row["status"], row["readyMs"], flush=True)
                elif self.path == "/error":
                    report.update(
                        status="interrupted",
                        error=row.get("message", "unknown device error"),
                    )
                elif self.path == "/done" and received == expected:
                    report["status"] = "complete"
                else:
                    raise ValueError("Incomplete run or unknown device report")
                save()
                self.reply(200, {})
            except (KeyError, ValueError, TypeError) as ex:
                self.reply(400, {"error": str(ex)})

    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists():
        raise FileExistsError("Choose a new measurement output path")
    if f"tcp:{PORT}" in command("reverse", "--list").split():
        raise RuntimeError(
            "Device port already forwarded; close the previous benchmark first"
        )
    with HTTPServer(("127.0.0.1", PORT), Receiver) as server:
        server.timeout = 2
        if "Success" not in command(
            "install", "-r", "-t", str(args.apk.resolve()), timeout=1200
        ):
            raise RuntimeError("Benchmark APK installation failed")
        if args.rtl:
            stage_rtl(adb, files, PACKAGE, not args.mask_only, args.openssl)
        else:
            command("shell", "run-as", PACKAGE, "pwd")
            for group, path, name, sha in files:
                stage(adb, group, path, name, sha)
        command("shell", "am", "force-stop", PACKAGE)
        command("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        try:
            save()
            command("shell", "am", "start", "-W", "-n", PACKAGE + "/.MainActivity")
            last_sample = time.monotonic()
            while report["status"] == "running":
                previous = len(received)
                server.handle_request()
                if len(received) != previous:
                    last_sample = time.monotonic()
                if not configured and time.monotonic() - last_sample > 120:
                    raise TimeoutError(
                        "APK did not request its config; check adb reverse and ReactNativeJS logcat"
                    )
                if time.monotonic() - last_sample > 1200:
                    raise TimeoutError("No complete sample from device in 20 minutes")
        finally:
            if report["status"] == "running":
                report["status"] = "interrupted"
            save()
            command("reverse", "--remove", f"tcp:{PORT}")
    if report["status"] != "complete":
        raise RuntimeError("Benchmark interrupted; inspect partial result")
    print(json.dumps(report["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
