"""Isolated, single-process benchmark adapter for the pinned combined-detector branch."""

import argparse
import hashlib
import importlib
import importlib.util
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from privmask.detection import Mention
from privmask.protocol import PrivacyError, fingerprint

COMMIT = "c3705193d1a5495d35165ef85157b0cc3f71e732"
FILES = (
    "__init__.py",
    "combined.py",
    "combined.toml",
    "detection.py",
    "ner.py",
    "privacy_filter.py",
    "protocol.py",
    "transport.py",
)
SOURCE_HASH = "14a0a04f7da522ad5c87d481f280ecdc30c04c5a9fbc2ba568a6981debd0100a"
DEFAULT_SOURCE = (
    Path(__file__).resolve().parents[1] / "runtime/pipeline-selection/combined-source"
)
NAMESPACE = "_identity_benchmark_combined_c3705193"
KLUE_REPOSITORY = "bespin-global/klue-roberta-base-ner"
KLUE_REVISION = "daa637dd049e84c4de093f195736cd96738d0c27"
KLUE_WEIGHTS = "92ed214d15859d6ae96a9264aa8b34a1ffc773a726a84a88cad717488e78de10"
KLUE_LABELS = {
    "B-PS": "B-NAME",
    "I-PS": "I-NAME",
    "B-OG": "B-ORGANIZATION",
    "I-OG": "I-ORGANIZATION",
}


def verify(source):
    hashes = [
        hashlib.sha256((source / name).read_bytes()).hexdigest() for name in FILES
    ]
    if hashlib.sha256("\n".join(hashes).encode()).hexdigest() != SOURCE_HASH:
        raise ValueError(
            "Unexpected combined-detector source; export from the pinned commit"
        )


def export_source(destination):
    destination.mkdir(parents=True, exist_ok=True)
    repository = Path(__file__).resolve().parents[2]
    for name in FILES:
        blob = subprocess.check_output(
            ["git", "-C", str(repository), "show", f"{COMMIT}:ai/privmask/{name}"]
        )
        (destination / name).write_bytes(blob)
    verify(destination)


def pinned_modules(source):
    verify(source)
    if NAMESPACE not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            NAMESPACE, source / "__init__.py", submodule_search_locations=[str(source)]
        )
        package = importlib.util.module_from_spec(spec)
        sys.modules[NAMESPACE] = package
        spec.loader.exec_module(package)
    return [
        importlib.import_module(f"{NAMESPACE}.{name}")
        for name in ("combined", "ner", "detection", "protocol")
    ]


class UnionNER:
    def __init__(self, fp32, int8):
        self.fp32, self.int8 = fp32, int8
        self.model = int8.model + "+" + fp32.model
        self.identity = fingerprint([int8.identity, fp32.identity])

    def raw_spans(self, text, window):
        return sorted(
            set(self.int8.raw_spans(text, window=window))
            | set(self.fp32.raw_spans(text, window=window))
        )


class Detector:
    def __init__(self, detector, pinned_error):
        self.impl = detector
        self.pinned_error = pinned_error
        self.source = detector.source
        self.model = detector.model
        self.strategy = detector.strategy
        self.prompt_version = detector.prompt_version + ";benchmark-contact-guards-v1"
        self.identity = fingerprint([COMMIT, detector.identity, self.prompt_version])

    def detect(self, text):
        try:
            return [Mention(**m.to_dict()) for m in self.impl.detect(text)]
        except self.pinned_error as exc:
            raise PrivacyError(exc.code, stage=exc.stage) from None


@contextmanager
def combined_frontend(ner_dir, precision="fp32", source_dir=None):
    """Use only in a dedicated benchmark process, covering prepare through restore."""
    if precision not in ("fp32", "int8", "union", "klue-fp32"):
        raise ValueError("unsupported combined NER backend")
    source = Path(
        source_dir or os.environ.get("CAPSTONE_COMBINED_SOURCE") or DEFAULT_SOURCE
    ).resolve()
    combined, ner, _, protocol = pinned_modules(source)
    if precision == "klue-fp32":
        with (Path(ner_dir) / "model.safetensors").open("rb") as weights:
            if hashlib.file_digest(weights, "sha256").hexdigest() != KLUE_WEIGHTS:
                raise ValueError("unexpected KLUE external ONNX weights")
    if precision == "union":
        selected = UnionNER(
            ner.NERDetector(ner_dir, quantized=False),
            ner.NERDetector(ner_dir, quantized=True),
        )
    else:
        selected = ner.NERDetector(ner_dir, quantized=(precision == "int8"))
    if precision == "klue-fp32":
        if selected.model != f"{KLUE_REPOSITORY}@{KLUE_REVISION}:model.onnx":
            raise ValueError("unexpected KLUE model revision")
        if not set(KLUE_LABELS).issubset(selected.labels.values()):
            raise ValueError("unexpected KLUE NER label map")
        selected.labels = {
            idx: KLUE_LABELS.get(label, label) for idx, label in selected.labels.items()
        }
        selected.identity = fingerprint([selected.identity, KLUE_WEIGHTS, KLUE_LABELS])
    detector = Detector(
        combined.CombinedDetector(
            ner=selected, strip_josa=False, strip_honorific=False
        ),
        protocol.PrivacyError,
    )
    yield detector


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export-source", required=True, type=Path)
    export_source(parser.parse_args().export_source)
