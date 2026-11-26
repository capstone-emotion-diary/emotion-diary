"""Replay both 19-request S26 Qwen arms using the same 24-diary scorer as Gemma."""

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gemma"))
from holdout import replay


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("raw", "ner", "e5", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    raw = json.loads(args.raw.read_bytes())
    if raw["status"] != "complete" or raw["measuredRequests"] != 38:
        raise ValueError("incomplete S26 Qwen run")
    result = {"raw_device": raw, "arms": {}}
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        for name in ("full", "staged"):
            samples = []
            for row in raw["samples"]:
                if row["warmup"]:
                    continue
                mode, case = row["case"].split("-", 1)
                if mode == name:
                    # The Java adapter converts any short handle back to the original ID.
                    samples.append(
                        {
                            "case": case,
                            "format": "original",
                            "repetition": 0,
                            "ok": "response" in row,
                            "response": row.get("response"),
                            "totalJudgeMs": row["judgeMs"],
                        }
                    )
            source, dest = tmp / "responses.json", tmp / "results.json"
            source.write_text(
                json.dumps({"state": "completed", "samples": samples}), "utf-8"
            )
            replay(source, args.ner, args.e5, dest)
            arm = json.loads(dest.read_bytes())
            result["arms"][name] = {
                k: arm[k] for k in ("scope", "quality", "judgeMedianMs", "cases")
            }
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )


if __name__ == "__main__":
    main()
