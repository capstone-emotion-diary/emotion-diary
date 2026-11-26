"""Build gold-free Android Gemma fixtures from existing identity snapshots."""

import argparse
import json
import sys
from pathlib import Path

from tokenizers import Tokenizer

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "ai"))
from benchmark.gemma_mobile_link_judge import render


def prepare(token_dir, paths, output):
    tokenizer = Tokenizer.from_file(str(token_dir / "tokenizer.json"))

    def request(case, system, user, grammar):
        canonical = render(system.replace(" /no_think", ""), user)
        return {
            "case": case,
            "text": canonical,
            "ids": tokenizer.encode(canonical, add_special_tokens=False).ids,
            "grammar": grammar,
        }

    cases = [
        request(item["case"], item["system"], item["prompt"], item["grammar"])
        for path in paths
        for item in json.loads(path.read_bytes())
        if item["format"] == "input"
    ]
    if len(cases) != len({case["case"] for case in cases}):
        raise ValueError("duplicate case")
    warm = request("arithmetic", "답은 숫자 하나입니다.", '{"text":"2와 2의 합"}', 'root ::= "4"')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"warmup": warm, "requests": cases}, ensure_ascii=False), "utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("token_dir", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("source", nargs="+", type=Path)
    args = p.parse_args()
    prepare(args.token_dir, args.source, args.out)
