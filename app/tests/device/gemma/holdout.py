"""Prepare gold-free Android requests or replay their answers through the desktop masker."""

import argparse
import gzip
import hashlib
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
AI = ROOT / "ai"
sys.path.insert(0, str(AI))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nano"))
from prepare_fixtures import prepare as prepare_android_prompts
from privmask.link_wire import encode
from privmask.linking import LocalLinkJudge
from privmask.protocol import PrivacyError
from score import domain_bundle, unique_object

STUDY = AI / "evaluation/pipeline-selection"
BUNDLES = STUDY / "identity-student/bundles.json.gz"
SUITE = STUDY / "staged-independent-24-v1.json"


def full_requests():
    rows = []
    for item in json.loads(gzip.decompress(BUNDLES.read_bytes())):
        if item["suite"] == SUITE.stem:
            system, prompt, grammar = encode(item["bundle"], "input")
            rows.append(
                {
                    "case": item["case"]["id"],
                    "format": "input",
                    "system": system,
                    "prompt": prompt,
                    "grammar": grammar,
                }
            )
    if len(rows) != 19:
        raise ValueError("unexpected number of model-routed diaries")
    return rows


def prepare(dest):
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "requests.json"
        source.write_text(json.dumps(full_requests(), ensure_ascii=False), "utf-8")
        return prepare_android_prompts(source, dest)


class DeviceAnswer(LocalLinkJudge):
    def __init__(self, response, prompt):
        super().__init__(wire_format="input")
        self.response = response
        self.prompt = prompt

    def decide(self, bundle):
        _, prompt, _ = encode(bundle, "input")
        if prompt != self.prompt:
            raise ValueError("candidate or text drift during replay")
        row = self.response
        if not row or not row.get("ok"):
            raise PrivacyError("invalid_model_response", stage="identity")
        answer = json.loads(row["response"], object_pairs_hook=unique_object)
        if row["format"] == "short":
            _, handles = domain_bundle(prompt)
            for decision in answer["decisions"]:
                if decision["action"] == "link_existing":
                    decision["target"] = handles[decision["target"]]
        return answer


def replay(report_path, assets, e5, dest):
    from benchmark.compare_masking_paths import quality
    from benchmark.confirmation_sampler_parity import policy_outcomes
    from privacy_memory.semantic import E5Embedder
    from privmask.detectors import build_detector
    from privmask.local import LocalStore
    from privmask.retrieval import CandidateRetriever
    from scripts.evaluate_diary_pipelines import evaluate_case
    from scripts.score_diary_records import rescore

    report = json.loads(report_path.read_bytes())
    responses = {r["case"]: r for r in report["samples"]}
    sources = {r["case"]: r["prompt"] for r in full_requests()}
    if (
        report["state"] != "completed"
        or len(report["samples"]) != 19
        or responses.keys() != sources.keys()
    ):
        raise ValueError("incomplete independent holdout")
    detector = build_detector("combined", ner_directory=assets)
    retriever = CandidateRetriever(E5Embedder(e5, model_file="model.onnx"), 5)
    results = []
    for case in json.loads(SUITE.read_bytes()):
        key = case["id"]
        judge = DeviceAnswer(responses.get(key), sources.get(key))
        store = LocalStore(":memory:")
        try:
            row = evaluate_case(
                case,
                store,
                detector,
                retriever,
                judge,
                collision_review=True,
                early_collision_review=True,
            )
        finally:
            store.close()
        if row["judge_calls"] != int(key in responses):
            raise ValueError("judge route drift")
        if policy_outcomes(rescore(case, row)) != policy_outcomes(row):
            raise ValueError("final token audit mismatch")
        results.append(row)
    times = [r["totalJudgeMs"] for r in responses.values()]
    summary = {
        "scope": "S26 judge; detector, retrieval, validation, SQLite finalization and scoring replayed on PC; no Android full pipeline time",
        "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
        "raw_device": report,
        "quality": quality(results),
        "judgeMedianMs": statistics.median(times),
        "cases": results,
    }
    dest.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", "utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare").add_argument("dest", type=Path)
    commands.add_parser("prepare-full").add_argument("dest", type=Path)
    run = commands.add_parser("replay")
    for key in ("report_path", "assets", "e5", "dest"):
        run.add_argument(key, type=Path)
    args = vars(parser.parse_args())
    command = args.pop("command")
    if command == "prepare":
        print(prepare(**args))
    elif command == "prepare-full":
        args["dest"].write_text(json.dumps(full_requests(), ensure_ascii=False), "utf-8")
    else:
        replay(**args)
