"""장기 합성 입력을 실제 NER·규칙·대응표 확인으로 검사한다. 외부 LLM은 부르지 않는다."""

import argparse
import json
import re
import uuid
from pathlib import Path

from privmask.local import LocalStore, MaskingEngine
from privmask.ner import NERDetector
from privmask.protocol import PrivacyError

AI = Path(__file__).parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ner-dir", type=Path, default=AI / "models/korean-pii-ner")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    plans = json.loads(
        (AI / "evaluation/conversation-scenarios.json").read_text(encoding="utf-8")
    )
    detector = NERDetector(args.ner_dir, quantized=True)
    store = LocalStore(args.output / "local.sqlite3")
    scope = "masking-eval"
    engine = MaskingEngine(store, scope)
    entities = {
        "club": store.register(
            scope, "PERSON", "박지민", label="동아리", aliases=["지민"]
        ),
        "lab": store.register(
            scope, "PERSON", "박지민", label="연구실", aliases=["지민"]
        ),
        "seoyun": store.register(scope, "PERSON", "김서윤", aliases=["서윤"]),
        "university": store.register(
            scope, "ORGANIZATION", "두별대학교", aliases=["두별대"]
        ),
    }
    rows = []
    try:
        for scenario, specs in plans.items():
            for spec in specs:
                text, rid = spec["text"], "eval_" + uuid.uuid4().hex
                truth, people_index = [], 0
                for match in re.finditer(
                    "박지민|김서윤|두별대학교|두별대|지민|서윤", text
                ):
                    if match.group() in {"박지민", "지민"}:
                        key = spec["jimin"][people_index]
                        people_index += 1
                    else:
                        key = (
                            "university"
                            if match.group().startswith("두별")
                            else "seoyun"
                        )
                    truth.append(
                        {
                            "start": match.start(),
                            "end": match.end(),
                            "entity": key,
                            "surface": match.group(),
                        }
                    )
                row = {"scenario": scenario, "case": spec["label"], "raw": text}
                rows.append(row)
                try:
                    prepared = engine.prepare(rid, text, detector, mode="unique_alias")
                    row["detected"] = prepared["mentions"]
                    row["model_misses"] = [
                        t["surface"]
                        for t in truth
                        if not any(
                            m["source"] == detector.source
                            and m["start"] <= t["start"]
                            and m["end"] >= t["end"]
                            for m in prepared["mentions"]
                        )
                    ]
                    decisions, conflicts = [], []
                    for mention in prepared["mentions"]:
                        matching = [
                            t
                            for t in truth
                            if t["start"] == mention["start"]
                            and t["end"] == mention["end"]
                        ]
                        if (
                            mention["type"] in {"PERSON", "ORGANIZATION"}
                            and len(matching) != 1
                        ):
                            conflicts.append(mention)
                            continue
                        if matching:
                            desired = entities[matching[0]["entity"]]
                            if mention["type"] != desired["type"] or (
                                mention["action"] == "select_existing"
                                and mention["entity_id"] != desired["entity_id"]
                            ):
                                conflicts.append(mention)
                                continue
                        if mention["action"] is None:
                            target = entities[matching[0]["entity"]]
                            decisions.append(
                                {
                                    "mention_id": mention["mention_id"],
                                    "action": "select_existing",
                                    "entity_id": target["entity_id"],
                                }
                            )
                    if conflicts:
                        row.update(status="needs_span_review", conflicts=conflicts)
                        continue
                    confirmation = (
                        {
                            "request_id": rid,
                            "local_fingerprint": prepared["local_fingerprint"],
                            "decisions": decisions,
                        }
                        if decisions
                        else None
                    )
                    payload = engine.finalize(rid, confirmation)
                    roundtrip = engine.roundtrip(rid)
                    if roundtrip != text:
                        raise RuntimeError("synthetic_roundtrip_mismatch")
                    row.update(
                        status="masked",
                        masked_text=payload["masked_text"],
                        manual_confirmations=len(decisions),
                        roundtrip=roundtrip,
                    )
                    if any(t["surface"] in payload["masked_text"] for t in truth):
                        row["status"] = "unmasked_synthetic_name"
                except PrivacyError as exc:
                    row.update(status="blocked", error=exc.code)
    finally:
        store.close()
    result = {
        "method": "actual local NER int8 + rules + registry; scripted user confirmation; no external model",
        "rows": rows,
        "counts": {
            status: sum(r["status"] == status for r in rows)
            for status in sorted({r["status"] for r in rows})
        },
        "model_misses": sum(len(r.get("model_misses", [])) for r in rows),
    }
    path = args.output / "report.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "counts": result["counts"],
                "model_misses": result["model_misses"],
                "report": str(path),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
