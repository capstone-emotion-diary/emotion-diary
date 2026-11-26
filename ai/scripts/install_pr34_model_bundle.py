"""Verify and unpack the team's PR #34 Android ZIP into a new model directory."""

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from zipfile import ZipFile

ARCHIVE_SHA256 = "d60d34f44f7ddd4b958269f19c5113243fcfe4b9db026cabdb76b124e201b1ab"
MANIFEST = (
    Path(__file__).resolve().parents[2]
    / "app/modules/local-identity/android/src/main/assets/generalization-assets.json"
)


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def install(archive, destination):
    expected = json.loads(MANIFEST.read_text("utf-8"))
    names = [*expected["files"], "generalization-assets.json", "device-parity.json"]
    if destination.exists():
        raise ValueError(f"Choose a new output directory: {destination}")
    with archive.open("rb") as source:
        if digest(source) != ARCHIVE_SHA256:
            raise ValueError("Android model ZIP checksum mismatch")
        source.seek(0)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with (
            ZipFile(source) as bundle,
            tempfile.TemporaryDirectory(dir=destination.parent) as temporary,
        ):
            if sorted(bundle.namelist()) != sorted(names):
                raise ValueError("Unexpected Android model ZIP contents")
            if json.loads(bundle.read("generalization-assets.json")) != expected:
                raise ValueError("Model manifest differs from the Android app")
            stage = Path(temporary) / "models"
            stage.mkdir()
            for name in names:
                target = stage / name
                with bundle.open(name) as entry, target.open("xb") as output:
                    shutil.copyfileobj(entry, output, 1024 * 1024)
                if name in expected["files"]:
                    with target.open("rb") as saved:
                        if digest(saved) != expected["files"][name]:
                            raise ValueError(f"Unexpected contents: {name}")
            stage.rename(destination)
    return expected["identity"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(f"Installed {install(args.archive, args.out)} in {args.out}")


if __name__ == "__main__":
    main()
