"""Install the exported identity models and conversation settings in the debug app."""

import argparse
import json
import os
import re
import shlex
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from scripts.export_android_models import digest
from scripts.run_android_validation import _stage_file

PACKAGE = "com.capstone.emotiondiary"
EMBEDDINGS = ("e5.onnx", "e5-normalizer.model", "e5-tokenizer.model")


def server_origin(value):
    url = urlsplit(value)
    local = url.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or url.path not in ("", "/")
        or not (url.scheme == "https" or (local and url.scheme == "http"))
    ):
        raise argparse.ArgumentTypeError(
            "Use an HTTPS origin or a loopback HTTP origin."
        )
    return value.rstrip("/")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models-dir", type=Path, default=Path("runtime/android-models")
    )
    parser.add_argument("--server", type=server_origin, default="http://127.0.0.1:8000")
    parser.add_argument(
        "--service-server", type=server_origin, default="http://127.0.0.1:8080"
    )
    parser.add_argument(
        "--scope", default=os.environ.get("CONVERSATION_SERVER_SCOPE", "demo")
    )
    parser.add_argument("--serial")
    args = parser.parse_args()
    token = os.environ.get("CONVERSATION_SERVER_TOKEN", "").strip()
    if token and len(token) < 16:
        parser.error(
            "A configured demo server token must contain at least 16 characters."
        )
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", args.scope):
        parser.error("Invalid conversation scope.")
    files = json.loads((args.models_dir / "manifest.json").read_text(encoding="utf-8"))[
        "files"
    ]
    names = (*EMBEDDINGS, "qwen.gguf")
    for name in names:
        if digest(args.models_dir / name) != files[name]:
            parser.error(f"Model checksum mismatch: {name}")
    config = {
        "server": args.server,
        "service_server": args.service_server,
        **({"scope": args.scope, "token": token} if token else {}),
        "models": {
            "qwenFilename": "qwen.gguf",
            "qwenSha256": files["qwen.gguf"],
            "embeddingHashes": {name: files[name] for name in EMBEDDINGS},
        },
    }
    adb = ["adb", "-s", args.serial] if args.serial else ["adb"]
    subprocess.run(
        [
            *adb,
            "shell",
            "run-as",
            PACKAGE,
            "mkdir",
            "-p",
            "files/identity-models",
            "no_backup",
        ],
        check=True,
    )
    for name in names:
        _stage_file(adb, PACKAGE, args.models_dir / name, files[name])
    # The service token travels over stdin. Keep it out of shell arguments and backups.
    install = "umask 077 && cat > no_backup/conversation.tmp && mv no_backup/conversation.tmp no_backup/conversation.json"
    remote = shlex.join(["run-as", PACKAGE, "sh", "-c", install])
    subprocess.run(
        [*adb, "shell", "-T", remote], input=json.dumps(config).encode(), check=True
    )


if __name__ == "__main__":
    main()
