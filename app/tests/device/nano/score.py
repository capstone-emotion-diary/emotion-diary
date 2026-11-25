"""Independently validate synthetic device replies with the project's real identity validator."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "ai"))
from privmask.detection import Mention
from privmask.linking import ContextResolver
from privmask.protocol import PrivacyError


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def domain_bundle(prompt):
    compact = json.loads(prompt)
    mentions = []
    handles = {}
    for m in compact["mentions"]:
        candidates = []
        for _, ref, refs, recent, alias, similarity in m["candidates"]:
            ident, canonical, label, state, aliases = compact["people"][
                int(ref[1:]) - 1
            ]
            handles.setdefault(ident, f"e{len(handles) + 1}")
            candidates.append(
                {
                    "entity_id": ident,
                    "type": m["type"],
                    "canonical": canonical,
                    "label": label,
                    "status": state,
                    "aliases": aliases,
                    "recent_in_session": recent,
                    "alias_match": alias,
                    "semantic_similarity": similarity,
                    "contexts": [compact["quotes"][n - 1] for n in refs],
                }
            )
        mentions.append(dict(m, candidates=candidates))
    return {"text": compact["text"], "mentions": mentions}, {
        v: k for k, v in handles.items()
    }


def score_report(report, fixtures):
    sources = {r["case"]: r for r in fixtures if r["format"] == "input"}
    results = []
    seen = set()
    for r in report.get("samples", []):
        case = r["case"]
        key = (case, r["repetition"])
        if case not in sources or key in seen:
            raise ValueError("unexpected or duplicate sample")
        seen.add(key)
        ref = sources[case]
        result = {
            "case": case,
            "repetition": r["repetition"],
            "judgeMs": r.get("totalJudgeMs"),
            "validated": False,
            "goldExact": False,
        }
        results.append(result)
        if not r.get("ok"):
            result["error"] = r.get("error", {}).get("type", "missing_model_response")
            continue
        try:
            bundle, handles = domain_bundle(ref["prompt"])
            reply = json.loads(r["response"], object_pairs_hook=unique_object)
            if r["format"] == "short":
                for d in reply["decisions"]:
                    if d["action"] == "link_existing":
                        d["target"] = handles[d["target"]]
            mentions = [Mention.from_dict(m) for m in bundle["mentions"]]
            plans = ContextResolver._validate(
                reply,
                mentions,
                {m["mention_id"]: m for m in bundle["mentions"]},
                bundle["text"],
            )
            ds = reply["decisions"]
            result.update(
                validated=True,
                actions=[d["action"] for d in ds],
                targets=[d["target"] for d in ds],
                finalPlanActions=[plans[m.mention_id]["action"] for m in mentions],
            )
            result["goldExact"] = (
                result["actions"] == ref["expectedActions"]
                and result["targets"] == ref["expectedTargets"]
                and [plans[m.mention_id]["entity_id"] for m in mentions]
                == ref["expectedEntityIds"]
            )
        except (ValueError, TypeError, KeyError, PrivacyError) as error:
            result["error"] = type(error).__name__
    return {
        "state": report["state"],
        "availability": report.get("finalStatus", report.get("initialStatus")),
        "complete": report["state"] == "completed"
        and set(sources) == {r["case"] for r in results},
        "scope": "Device judge with common host-side validated semantics. Not end-to-end ready time.",
        "samples": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    data = score_report(
        json.loads(args.report.read_bytes()), json.loads(args.source.read_bytes())
    )
    args.out.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
