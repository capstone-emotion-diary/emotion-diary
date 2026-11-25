"""CPU-only synthetic full-mask and contact-boundary checks for the combined benchmark adapter."""

import argparse
import json
import tempfile
from pathlib import Path

from benchmark.combined_frontend import COMMIT, SOURCE_HASH, combined_frontend
from privmask.detection import Mention
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import PrivacyError

CASES = (
    ("dotted_landline", "연락처는 02.0000.1234다.", [("PHONE", "02.0000.1234")]),
    ("dotted_mobile", "연락처는 010.0000.5678이다.", [("PHONE", "010.0000.5678")]),
    ("organization", "서울대학교에서 강의가 있었다.", [("ORGANIZATION", "서울대학교")]),
    (
        "two_people",
        "어제 최은채와 강지후를 만났다.",
        [("PERSON", "최은채"), ("PERSON", "강지후")],
    ),
)


class Mentions:
    source = "fixture"

    def __init__(self, spans=()):
        self.spans = spans

    def detect(self, text):
        return [
            Mention(
                f"m{i}",
                kind,
                surface,
                text.index(surface),
                text.index(surface) + len(surface),
                "fixture",
            )
            for i, (kind, surface) in enumerate(self.spans, 1)
        ]


def echo(request, text):
    return {
        "request_id": request,
        "response_source": "model",
        "masked_response": text,
        "retrieved_record_ids": [],
        "retrieved_entity_refs": [],
    }


def blocked(code, operation):
    try:
        operation()
    except PrivacyError as exc:
        if exc.code != code:
            raise
        return exc.code
    raise AssertionError(f"Expected blocking error: {code}")


def run(args):
    report = {
        "commit": COMMIT,
        "source_hash": SOURCE_HASH,
        "precision": args.precision,
        "scope": "Python file SQLite + actual CPU NER; no Qwen, external data, server or network; synthetic first-seen entities",
        "checks": {},
        "cases": [],
    }
    record = report["checks"]
    with tempfile.TemporaryDirectory() as temporary:
        store = LocalStore(str(Path(temporary) / "test.sqlite3"))
        try:
            engine = MaskingEngine(store, "synthetic")
            _, phone_text, phone_spans = CASES[0]
            engine.prepare("raw-annotated", phone_text, Mentions(phone_spans))
            stale = engine.finalize("raw-annotated")
            assert phone_text != stale["masked_text"]
            record["production_normalizes_extended_phone"] = True
            # Simulate an old DB containing a payload issued before the format was supported.
            engine.prepare("legacy-missed", phone_text, Mentions())
            stale.update(
                request_id="legacy-missed", masked_text=phone_text, entity_refs=[]
            )
            store.db.execute(
                "UPDATE requests SET payload=? WHERE scope=? AND request_id=?",
                (json.dumps(stale), "synthetic", "legacy-missed"),
            )
            with combined_frontend(
                args.ner_dir, args.precision, args.source_dir
            ) as detector:
                report["detector_identity"] = detector.identity
                for request, text, spans in CASES:
                    prepared = engine.prepare(request, text, detector)
                    assert [
                        (m["type"], m["surface"]) for m in prepared["mentions"]
                    ] == spans and not prepared["pending"]
                    payload = engine.finalize(request)
                    assert all(s not in payload["masked_text"] for _, s in spans)
                    assert len(payload["entity_refs"]) == len(spans)
                    assert engine.roundtrip(request) == text
                    assert (
                        engine.restore(request, echo(request, payload["masked_text"]))[
                            "restored_text"
                        ]
                        == text
                    )
                    report["cases"].append(
                        {
                            "id": request,
                            "finalized": True,
                            "exact_roundtrip": True,
                            "restored_echo": True,
                            "clear_gold_surfaces": 0,
                            "token_types": [r["type"] for r in payload["entity_refs"]],
                        }
                    )
                engine.prepare("missed", phone_text, Mentions())
                record["outgoing_final_guard"] = blocked(
                    "unmasked_contact", lambda: engine.finalize("missed")
                )
                record["failed_finalization_did_not_commit"] = blocked(
                    "request_not_finalized", lambda: engine.payload("missed")
                )
                record["cached_replay_guard"] = blocked(
                    "unmasked_contact", lambda: engine.finalize("legacy-missed")
                )
                record["cached_payload_guard"] = blocked(
                    "unmasked_contact", lambda: engine.payload("legacy-missed")
                )
                record["raw_response_guard"] = blocked(
                    "generated_unmasked_contact",
                    lambda: engine.restore(
                        "organization", echo("organization", phone_text)
                    ),
                )
                record["token_allowlist_guard"] = blocked(
                    "response_token_not_allowed",
                    lambda: engine.restore(
                        "organization", echo("organization", "[PERSON_999]")
                    ),
                )
                invalid = "02/0000/1234"
                record["unsupported_annotated_format"] = blocked(
                    "unsupported_phone_format",
                    lambda: engine.prepare(
                        "invalid", invalid, Mentions([("PHONE", invalid)])
                    ),
                )
                record["invalid_request_unavailable"] = blocked(
                    "request_not_finalized", lambda: engine.payload("invalid")
                )
                # Same normalized number maps to one token while the original surface remains roundtrippable.
                alt = phone_text.replace(".0000.", "-0000-")
                engine.prepare("same-normalized", alt, detector)
                assert (
                    engine.finalize("same-normalized")["entity_refs"]
                    == engine.payload("dotted_landline")["entity_refs"]
                )
                assert engine.roundtrip("same-normalized") == alt
                record["hyphen_dotted_same_entity"] = True
            engine.prepare("again", phone_text, Mentions(phone_spans))
            assert phone_text != engine.finalize("again")["masked_text"]
            record["production_guard_after_context"] = True
        finally:
            store.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "checks": len(record),
                "cases": len(report["cases"]),
                "precision": args.precision,
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ner-dir", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument(
        "--precision", choices=["int8", "fp32", "union", "klue-fp32"], default="fp32"
    )
    parser.add_argument("--out", type=Path, required=True)
    run(parser.parse_args())
