"""Compare Korean masking front ends on frozen diaries and a local KDPII V3 copy.

The external corpus is never written to the result. An annotation counts as
covered only when every original character is covered; the stricter span count
additionally requires the exact type and both boundaries.
"""

import argparse
import collections
import hashlib
import json
import math
import random
import statistics
import sys
import time
from pathlib import Path

KDPII_MD5 = "419921a5e153e8346b6d320d5f084a4a"
LABELS = {
    "PS_NAME": "PERSON",
    "OG_WORKPLACE": "ORGANIZATION",
    "QT_PHONE": "PHONE",
    "QT_MOBILE": "PHONE",
    "TMI_EMAIL": "EMAIL",
}


def external_examples(path, count, split):
    source = path.read_bytes()
    if hashlib.md5(source).hexdigest() != KDPII_MD5:
        raise ValueError("expected Zenodo record 16759166 / PII_dataset_V3.json")
    rng = random.Random(4070)
    eligible = []
    invalid = 0
    for index, dialogue in enumerate(json.loads(source)):
        possible = []
        for turn, item in enumerate(dialogue["sentence"]):
            text = item["form"]
            labels = [e for e in item["PNE"] if e["label"] in LABELS]
            if not labels:
                continue
            if any(
                not (0 <= e["begin"] < e["end"] <= len(text))
                or text[e["begin"] : e["end"]] != e["form"]
                for e in labels
            ):
                invalid += 1
                continue
            gold = [
                (LABELS[e["label"]], e["begin"], e["end"], e["label"]) for e in labels
            ]
            possible.append((f"{index}/{turn}", text, gold))
        if possible:
            eligible.append(rng.choice(possible))
    # Screening and confirmation must use distinct dialogues even if their
    # requested sizes differ. Freeze the 1,200 original screen IDs first.
    screened = rng.sample(eligible, 1200)
    if split == "screen":
        if count > len(screened):
            raise ValueError("screen size exceeds the frozen allocation")
        return screened[:count], invalid
    used = {e[0].split("/")[0] for e in screened}
    remaining = [e for e in eligible if e[0].split("/")[0] not in used]
    return rng.sample(remaining, count), invalid


def diary_examples(path):
    examples = []
    for case in json.loads(path.read_text(encoding="utf-8")):
        labels = [
            (m["type"], m["start"], m["end"], m["type"])
            for m in case["mentions"]
            if m["source"] in ("name", "contact")
        ]
        examples.append((case["id"], case["text"], labels))
    return examples


def evaluate(examples, detector, error_type, include_ids):
    by_label = collections.defaultdict(collections.Counter)
    totals = collections.Counter()
    errors = collections.Counter()
    elapsed = []
    incomplete_ids = []
    for case_id, text, gold in examples:
        start = time.perf_counter()
        try:
            result = [(m.type, m.start, m.end) for m in detector.detect(text)]
        except error_type as exc:
            errors[exc.code] += 1
            result = []
        elapsed.append((time.perf_counter() - start) * 1000)
        found = set(result)
        gold_ranges = {(t, a, b) for t, a, b, _ in gold}
        totals["predicted_spans"] += len(found)
        totals["exact_predicted_spans"] += len(found.intersection(gold_ranges))
        covered_chars = {i for _, a, b in found for i in range(a, b)}
        incomplete = False
        for kind, a, b, dataset_label in gold:
            c = by_label[dataset_label]
            c["gold"] += 1
            if (kind, a, b) in found:
                c["exact"] += 1
            if all(i in covered_chars for i in range(a, b)):
                c["covered"] += 1
            else:
                incomplete = True
        totals["cases"] += 1
        totals["positive_cases"] += bool(gold)
        totals["incomplete_positive_cases"] += incomplete
        if include_ids and incomplete:
            incomplete_ids.append(case_id)
    return {
        "totals": dict(totals),
        "by_label": dict(by_label),
        "detect_p50_ms": round(statistics.median(elapsed), 3),
        "detect_p95_ms": round(sorted(elapsed)[math.ceil(len(elapsed) * 0.95) - 1], 3),
        "error_counts": dict(errors),
        "sample_ids_sha256": hashlib.sha256(
            "\n".join(e[0] for e in examples).encode()
        ).hexdigest(),
        **({"incomplete_case_ids": incomplete_ids} if include_ids else {}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diaries", type=Path, required=True)
    parser.add_argument("--kdpii", type=Path, required=True)
    parser.add_argument("--count", type=int, default=1200)
    parser.add_argument("--ner-dir", type=Path, required=True)
    parser.add_argument("--split", choices=("screen", "confirm"), default="screen")
    parser.add_argument(
        "--detector",
        choices=(
            "int8",
            "fp32",
            "combined",
            "combined-untrimmed",
            "combined-fp32-untrimmed",
            "combined-union-untrimmed",
        ),
        required=True,
    )
    parser.add_argument(
        "--implementation-root", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.implementation_root.resolve()))
    from privmask.ner import NERDetector
    from privmask.protocol import PrivacyError

    diaries = diary_examples(args.diaries)
    public, invalid = external_examples(args.kdpii, args.count, args.split)
    start = time.perf_counter()
    detector = NERDetector(args.ner_dir, quantized="fp32" not in args.detector)
    if args.detector.startswith("combined"):
        from privmask.combined import CombinedDetector

        if args.detector == "combined-union-untrimmed":
            int8 = detector
            fp32 = NERDetector(args.ner_dir, quantized=False)

            class Union:
                model = int8.model + "+" + fp32.model

                def raw_spans(self, text, window):
                    return sorted(
                        set(int8.raw_spans(text, window=window))
                        | set(fp32.raw_spans(text, window=window))
                    )

            detector = Union()
        settings = (
            {"strip_josa": False, "strip_honorific": False}
            if args.detector.endswith("untrimmed")
            else {}
        )
        detector = CombinedDetector(ner=detector, **settings)
    init_ms = (time.perf_counter() - start) * 1000
    detector.detect("저녁 산책을 다녀왔다.")
    report = {
        "detector": args.detector,
        "model_identity": detector.identity,
        "init_ms": round(init_ms, 1),
        "diary_sha256": hashlib.sha256(args.diaries.read_bytes()).hexdigest(),
        "external_md5": KDPII_MD5,
        "external_split": args.split,
        "external_annotation_offset_error_turns_excluded": invalid,
        "diaries": evaluate(diaries, detector, PrivacyError, True),
        "kdpii": evaluate(public, detector, PrivacyError, False),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
