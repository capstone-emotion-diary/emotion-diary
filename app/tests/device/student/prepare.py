"""Prepare input matrices from the held-out synthetic diaries and PC predictions."""

import argparse
import gzip
import json
import shutil
import sys
from pathlib import Path

import onnxruntime as ort

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "ai"))
from benchmark.student_identity_data import choices
from benchmark.student_identity_runtime import make_features


def prepare(bundle_file, heads, assets):
    assets.mkdir(parents=True, exist_ok=True)
    rows = []
    for kind in ("fp32", "int8"):
        shutil.copyfile(heads / f"distilled-{kind}.onnx", assets / f"{kind}.onnx")
    sessions = {
        kind: ort.InferenceSession(
            str(assets / f"{kind}.onnx"), providers=["CPUExecutionProvider"]
        )
        for kind in ("fp32", "int8")
    }
    with gzip.open(bundle_file, "rt", encoding="utf-8") as f:
        for item in json.load(f):
            case = item["case"]["id"]
            if not case.startswith("blind24-"):
                continue
            bundle = item["bundle"]
            for index, mention in enumerate(bundle["mentions"]):
                features = make_features(bundle, index, choices(bundle, index))
                reference = {
                    kind: int(session.run(None, {"features": features})[0].argmax())
                    for kind, session in sessions.items()
                }
                rows.append(
                    {
                        "case": case,
                        "mention": mention["mention_id"],
                        "features": features.tolist(),
                        "reference": reference,
                    }
                )
    if len(rows) != 33:
        raise ValueError("unexpected holdout fixture count")
    (assets / "rows.json").write_text(json.dumps(rows, separators=(",", ":")), "utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bundle_file", "heads", "assets"):
        parser.add_argument(name, type=Path)
    options = parser.parse_args()
    prepare(options.bundle_file, options.heads, options.assets)
