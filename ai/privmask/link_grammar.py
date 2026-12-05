"""요청별 후보/멘션/원문 인용에 한정한 GBNF. 의미 판단은 여전히 모델 책임이다."""

import json

from .linking import reference_surface


def decision_grammar(bundle):
    def literal(value):
        return json.dumps(value, ensure_ascii=False)

    def string(value):
        return literal(json.dumps(value, ensure_ascii=False, separators=(",", ":")))

    text = bundle["text"]
    rules = []
    mentions = bundle["mentions"]
    for index, mention in enumerate(mentions):
        # Evidence is a selected original quote, never a generated profile description.
        quotes = [
            mention["surface"],
            text[max(0, mention["start"] - 60) : mention["end"] + 60],
            text,
        ]
        quotes = list(dict.fromkeys(q for q in quotes if 0 < len(q) <= 160))
        if not quotes:
            quotes = [text[mention["start"] : mention["start"] + 160]]
        evidence = "(" + " | ".join(string(q) for q in quotes) + ")"
        branches = []

        def branch(action, targets, proof):
            if not targets:
                return
            target = "(" + " | ".join(string(t) for t in targets) + ")"
            branches.append(
                " ".join(
                    [
                        string(action),
                        literal(',"target":'),
                        target,
                        literal(',"evidence":'),
                        proof,
                        literal("}"),
                    ]
                )
            )

        branch(
            "link_existing", [c["entity_id"] for c in mention["candidates"]], evidence
        )
        branch(
            "link_mention",
            [m["mention_id"] for m in mentions[:index] if m["type"] == mention["type"]],
            evidence,
        )
        if mention["type"] == "PERSON" or not reference_surface(mention["surface"]):
            branch("create_new", [""], evidence)
        if mention["type"] != "PERSON":
            branch("unresolved", [""], string(""))
        prefix = literal(
            '{"mention_id":'
            + json.dumps(mention["mention_id"], ensure_ascii=False)
            + ',"action":'
        )
        rules.append(f"decision{index} ::= {prefix} (" + " | ".join(branches) + ")")
    body = f" {literal(',')} ".join(f"decision{i}" for i in range(len(mentions)))
    root_start = literal('{"decisions":[')
    root_end = literal("]}")
    return f"root ::= {root_start} {body} {root_end}\n" + "\n".join(rules) + "\n"
