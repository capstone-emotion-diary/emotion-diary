"""Stage pinned model bytes for Android. Run with --help for the CLI."""

import argparse
import gzip
import hashlib
import json
import shutil
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

MODULE = Path(__file__).resolve().parent
CHUNK_SIZE = 64 * 1024 * 1024
GROUPS = ("identity", "generalization")


def pins(group):
    path = MODULE / (
        "offline-identity-lock.json"
        if group == "identity"
        else "src/main/assets/generalization-assets.json"
    )
    return json.loads(path.read_text("utf-8"))["files"]


def part_name(name, index):
    return f"{name}.part{index:03d}.gz"


def compress(path, block):
    with (
        path.open("xb") as sink,
        gzip.GzipFile(
            filename="", mode="wb", fileobj=sink, mtime=0, compresslevel=6
        ) as out,
    ):
        out.write(block)


def stage_file(source, dest, expected, pool):
    digest = hashlib.sha256()
    size = parts = 0
    pending = deque()
    with source.open("rb") as src:
        while block := src.read(CHUNK_SIZE):
            digest.update(block)
            size += len(block)
            pending.append(
                pool.submit(compress, dest / part_name(source.name, parts), block)
            )
            parts += 1
            if len(pending) == 4:
                pending.popleft().result()
    for job in pending:
        job.result()
    if size == 0 or digest.hexdigest() != expected:
        raise ValueError(f"Invalid source SHA-256: {source}")
    print(f"{dest.name}/{source.name}: {size} bytes in {parts} parts", flush=True)
    return {"size": size, "sha256": expected, "parts": parts}


def verify(root, export_catalog=None):
    manifest = json.loads((root / "manifest.json").read_text("utf-8"))
    if (
        manifest["version"] != 1
        or manifest["compression"] != "gzip"
        or set(manifest["groups"]) != set(GROUPS)
    ):
        raise ValueError("Invalid offline model manifest")
    expected_paths = {"manifest.json"}
    downloads = {"version": 1, "chunkSize": CHUNK_SIZE, "groups": {}}
    for group in GROUPS:
        downloads["groups"][group] = {}
        records = manifest["groups"][group]
        trusted = pins(group)
        if records.keys() != trusted.keys():
            raise ValueError(f"Invalid model set: {group}")
        for name, expected in trusted.items():
            record = records[name]
            size, parts = record["size"], record["parts"]
            if (
                not 0 < size
                or parts != (size + CHUNK_SIZE - 1) // CHUNK_SIZE
                or record["sha256"] != expected
            ):
                raise ValueError(f"Invalid manifest record: {name}")
            digest = hashlib.sha256()
            chunks = []
            for index in range(parts):
                part = Path(group) / part_name(name, index)
                expected_paths.add(part.as_posix())
                part_size = 0
                chunk_digest = hashlib.sha256()
                with gzip.open(root / part, "rb") as stream:
                    while block := stream.read(1024 * 1024):
                        part_size += len(block)
                        if part_size > CHUNK_SIZE:
                            raise ValueError(f"Oversized model part: {part}")
                        digest.update(block)
                        chunk_digest.update(block)
                if part_size != min(CHUNK_SIZE, size - index * CHUNK_SIZE):
                    raise ValueError(f"Incomplete model part: {part}")
                chunks.append(chunk_digest.hexdigest())
            if digest.hexdigest() != expected:
                raise ValueError(f"Reconstructed SHA-256 mismatch: {name}")
            downloads["groups"][group][name] = {
                "size": size, "sha256": expected, "chunks": chunks
            }
    found = {
        path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()
    }
    if found != expected_paths:
        raise ValueError("Unexpected files in offline-models")
    if export_catalog:
        export_catalog.write_text(json.dumps(downloads, indent=2) + "\n", encoding="utf-8")
    else:
        catalog = MODULE / "src/main/assets/model-downloads.json"
        if downloads != json.loads(catalog.read_text(encoding="utf-8")):
            raise ValueError("Staged model chunks differ from the Android download catalog")
    print("Verified nine reconstructed model files.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, required=True, help="Asset root ending in offline-models"
    )
    parser.add_argument("--identity-dir", type=Path)
    parser.add_argument("--generalization-dir", type=Path)
    parser.add_argument(
        "--export-catalog", type=Path,
        help="With --verify, write the trusted Android download catalog after verifying all source digests",
    )
    parser.add_argument(
        "--verify", action="store_true", help="Verify a previously staged asset root"
    )
    args = parser.parse_args()
    root = args.output.resolve()
    if root.name != "offline-models":
        parser.error("--output must end in offline-models")
    if args.verify:
        verify(root, args.export_catalog)
        return
    if args.export_catalog:
        parser.error("--export-catalog requires --verify")
    if not args.identity_dir or not args.generalization_dir:
        parser.error("Staging requires both --identity-dir and --generalization-dir")
    root.parent.mkdir(parents=True, exist_ok=True)
    if root.exists():
        if not root.is_dir():
            raise ValueError(f"Expected a directory: {root}")
        verify(root)
        return
    manifest = {"version": 1, "compression": "gzip", "groups": {}}
    candidate = root.parent / f".offline-models-{uuid4().hex}"
    candidate.mkdir()
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for group, source in zip(
                GROUPS, (args.identity_dir, args.generalization_dir)
            ):
                dest = candidate / group
                dest.mkdir(parents=True)
                manifest["groups"][group] = {
                    name: stage_file(source / name, dest, expected, pool)
                    for name, expected in pins(group).items()
                }
        with (candidate / "manifest.json").open(
            "w", encoding="utf-8", newline="\r\n"
        ) as output:
            output.write(json.dumps(manifest, indent=2) + "\n")
        verify(candidate)
        candidate.rename(root)
    finally:
        if candidate.exists():
            shutil.rmtree(candidate)


if __name__ == "__main__":
    main()
