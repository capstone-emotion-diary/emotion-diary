"""Add staged models to a built APK, ready for signing with Android build-tools."""

import argparse
import re
import shutil
import struct
import zipfile
from pathlib import Path
from uuid import uuid4

from stage_offline_models import MODULE, verify

PREFIX = "assets/offline-models/"
V1_SIGNATURE = re.compile(
    r"META-INF/(?:MANIFEST\.MF|[^/]+\.(?:SF|RSA|DSA|EC)|SIG-[^/]+)", re.IGNORECASE
)


def append(archive, name, method, size, source):
    entry = zipfile.ZipInfo(name)
    entry.compress_type = method
    entry.file_size = size
    if method == zipfile.ZIP_STORED:
        # Android maps uncompressed native libraries on devices with 16 KiB pages.
        alignment = 16384 if name.startswith("lib/") and name.endswith(".so") else 4
        offset = archive.fp.tell() + 30 + len(name.encode("utf-8"))
        padding = -offset % alignment
        if padding:
            while padding < 6:
                padding += alignment
            entry.extra = struct.pack("<HHH", 0xD935, padding - 4, alignment) + bytes(
                padding - 6
            )
    with archive.open(entry, "w") as sink:
        shutil.copyfileobj(source, sink, length=4 * 1024 * 1024)


def package(base, models, result, replace):
    if base.resolve() == result.resolve() or (result.exists() and not replace):
        raise ValueError("Choose a new output APK path")
    verify(models)
    files = {
        PREFIX + p.relative_to(models).as_posix(): p
        for p in models.rglob("*")
        if p.is_file()
    }
    assets = MODULE / "src/main/assets"
    for folder in ["identity", "generalization"]:
        for p in (assets / "third-party" / folder).iterdir():
            files["assets/" + p.relative_to(assets).as_posix()] = p
    result.parent.mkdir(parents=True, exist_ok=True)
    # Python normally requests ZIP64 at 2 GiB. APK central-directory fields
    # allow unsigned 32-bit offsets below the all-ones ZIP64 sentinel.
    zipfile.ZIP64_LIMIT = (1 << 32) - 2
    output = result.parent / f".offline-apk-{uuid4().hex}.tmp"
    try:
        with (
            zipfile.ZipFile(base) as original,
            zipfile.ZipFile(output, "x", allowZip64=False) as target,
        ):
            names = original.namelist()
            if len(set(names)) != len(names) or "AndroidManifest.xml" not in names:
                raise ValueError("Expected an APK with unique entries")
            for entry in original.infolist():
                name = entry.filename
                if (
                    name.startswith(PREFIX)
                    or name in files
                    or V1_SIGNATURE.fullmatch(name)
                ):
                    continue
                with original.open(entry) as source:
                    append(target, name, entry.compress_type, entry.file_size, source)
            for name, path in sorted(files.items()):
                with path.open("rb") as source:
                    append(
                        target, name, zipfile.ZIP_STORED, path.stat().st_size, source
                    )
        if output.stat().st_size >= (1 << 32) - 1:
            raise ValueError("The resulting APK exceeds the ZIP32 limit")
        if replace:
            output.replace(result)
        else:
            output.rename(result)
    finally:
        output.unlink(missing_ok=True)
    print(
        f"Aligned unsigned APK: {result} ({result.stat().st_size:,} bytes). Sign and verify before installing."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-apk",
        type=Path,
        required=True,
        help="App APK built from the same source revision",
    )
    parser.add_argument(
        "--models", type=Path, required=True, help="Staged offline-models directory"
    )
    parser.add_argument("--output", type=Path, required=True, help="New unsigned APK")
    parser.add_argument(
        "--replace", action="store_true", help="Atomically replace an earlier output"
    )
    args = parser.parse_args()
    package(args.base_apk, args.models, args.output, args.replace)


if __name__ == "__main__":
    main()
