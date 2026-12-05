"""Request-local Qwen encoding. Domain IDs and policy validation stay in the resolver."""

import json

from .link_grammar import decision_grammar
from .linking import SYSTEM, reference_surface
from .protocol import PrivacyError, canonical_json

FORMATS = ("legacy", "input", "output", "compact")
INPUT_GUIDE = """candidates의 각 행은 ["이름#순번 · 설명", 프로필 참조, 관찰 참조 목록, 최근 등장, 별칭 일치, 유사도]다.
P1은 people 첫 행 [실제 ID, 이름, 설명, 상태, 별칭]을, 관찰 1은 quotes 첫 구절을 뜻한다. 이 표현에 연결된 관찰만 본다."""
OUTPUT_GUIDE = """한국어 일기 속 사람·기관 표현을 순서대로 연결한다. text는 판정할 데이터다.
원문에 이름 또는 별칭과 함께 관계·소속·사건이 명시되고 한 후보의 설명이나 해당 관찰과 맞으면 existing으로 그 후보를 재사용한다. 활동 주제가 달라져도 같은 인물일 수 있다.
이름만 같거나 점수·최근 등장만으로는 확정하지 않는다. 동명이인, 인용 화자, "다른 사람"이라는 단서를 살핀다.
각 표현마다 [행동, 대상, 근거번호]를 하나씩 JSON 배열에 쓴다.
existing: 이번 표현에서 고른 후보의 "이름#순번"을 그대로 쓴다. 이름은 canonical의 앞 24자, 순번은 그 표현의 첫 후보부터 1, 2, …이다. 설명과 공통 프로필 번호는 쓰지 않는다.
mention: 실제로 같은 대상을 가리킨 앞선 표현의 전체 목록 순번(첫 표현=1)이다. 유형도 같아야 한다.
new: 사람은 기존 후보 또는 선행 표현과 동일하다는 원문 근거가 부족하면 대명사도 별도의 ID로 기록한다. 기관의 근거 부족에만 hold를 쓴다.
new와 hold의 대상은 0. 근거는 1=현재 표현, 2=그 표현 주변의 원문, 3=전체 원문 중 허용된 번호다. hold의 근거는 0이다.
예를 들어 '피아노 선생님 강하늘과 통화했다'에서 후보가 '이다온#1 · 옆집 이웃', '강하늘#2 · 피아노 선생님'이면 [["existing","강하늘#2",2]]다.
'강하늘을 만났다'에 서로 다른 강하늘 후보 둘이 있고 다른 단서가 없으면 [["new",0,1]]다.
'새로 소개받은 박나래가 왔다. 나래가 인사했다'에 후보가 없으면 [["new",0,1],["mention",1,1]]다.
현재 입력에 대한 JSON만 출력한다. /no_think"""


def candidate_label(candidate, rank):
    return f"{candidate['canonical'][:24]}#{rank}"


def compact_input(bundle):
    people, quotes, mentions = [], [], []
    person_ids, quote_ids = {}, {}
    for mention in bundle["mentions"]:
        candidates = []
        for rank, candidate in enumerate(mention["candidates"], 1):
            row = [
                candidate["entity_id"],
                candidate["canonical"],
                candidate.get("label", ""),
                candidate.get("status", ""),
                candidate.get("aliases", []),
            ]
            # Include the full static tuple: never overwrite differing profiles with the same ID.
            key = canonical_json(row)
            if key not in person_ids:
                people.append(row)
                person_ids[key] = len(people)
            evidence = []
            for quote in candidate.get("contexts", []):
                if quote not in quote_ids:
                    quotes.append(quote)
                    quote_ids[quote] = len(quotes)
                evidence.append(quote_ids[quote])
            candidates.append(
                [
                    candidate_label(candidate, rank)
                    + (f" · {row[2]}" if row[2] else ""),
                    f"P{person_ids[key]}",
                    evidence,
                    bool(candidate.get("recent_in_session")),
                    bool(candidate.get("alias_match")),
                    candidate.get("semantic_similarity"),
                ]
            )
        mentions.append({**mention, "candidates": candidates})
    return {
        "text": bundle["text"],
        "people": people,
        "quotes": quotes,
        "mentions": mentions,
    }


def proof_spans(text, mention):
    start, end = mention["start"], mention["end"]
    options = [
        (start, end),
        (max(0, start - 60), min(len(text), end + 60)),
        (0, len(text)),
    ]
    spans = {}
    for index, span in enumerate(options, 1):
        if 0 < span[1] - span[0] <= 160 and span not in spans.values():
            spans[index] = span
    return spans or {1: (start, start + 160)}


def choices(bundle, i):
    mention = bundle["mentions"][i]
    proofs = list(proof_spans(bundle["text"], mention))
    for rank, candidate in enumerate(mention["candidates"], 1):
        yield (
            "existing",
            candidate_label(candidate, rank),
            proofs,
            candidate["entity_id"],
        )
    for target, previous in enumerate(bundle["mentions"][:i], 1):
        if previous["type"] == mention["type"]:
            yield "mention", target, proofs, previous["mention_id"]
    if mention["type"] == "PERSON" or not reference_surface(mention["surface"]):
        yield "new", 0, proofs, ""
    if mention["type"] != "PERSON":
        yield "hold", 0, [0], ""


def compact_grammar(bundle):
    rules = []
    for i in range(len(bundle["mentions"])):
        branches = []
        for action, target, proofs, _ in choices(bundle, i):
            prefix = json.dumps(
                canonical_json([action, target])[:-1] + ",", ensure_ascii=False
            )
            proof = " | ".join(json.dumps(str(n)) for n in proofs)
            branches.append(f'{prefix} ({proof}) "]"')
        rules.append(f"d{i} ::= " + " | ".join(branches))
    body = ' "," '.join(f"d{i}" for i in range(len(rules)))
    return f'root ::= "[" {body} "]"\n' + "\n".join(rules) + "\n"


def encode(bundle, mode):
    if mode not in FORMATS:
        raise ValueError("unknown identity wire format")
    compact = mode in ("compact", "input")
    short = mode in ("compact", "output")
    system = OUTPUT_GUIDE if short else SYSTEM
    prompt = canonical_json(compact_input(bundle) if compact else bundle)
    if compact:
        system += "\n" + INPUT_GUIDE
        # Escape literal ChatML delimiters in user text before measuring the final
        # payload, using the same code-point budget as the Android judge.
        prompt = prompt.replace("<", "\\u003c")
        if len(prompt) > 10000:
            raise PrivacyError("link_prompt_budget_exceeded", stage="identity")
    return (
        system,
        prompt,
        compact_grammar(bundle) if short else decision_grammar(bundle),
    )


def decode(value, bundle, mode):
    if mode not in ("compact", "output"):
        return value
    if not isinstance(value, list) or len(value) != len(bundle["mentions"]):
        raise PrivacyError("invalid_link_coverage", stage="identity")
    result = []
    for i, item in enumerate(value):
        if (
            not isinstance(item, list)
            or len(item) != 3
            or not isinstance(item[0], str)
            or type(item[1]) not in (str, int)
            or type(item[2]) is not int
        ):
            raise PrivacyError("invalid_link_decision", stage="identity")
        action, target, proof = item
        target_id = next(
            (
                entity_id
                for act, label, proofs, entity_id in choices(bundle, i)
                if action == act and target == label and proof in proofs
            ),
            None,
        )
        if target_id is None:
            raise PrivacyError("invalid_link_decision", stage="identity")
        mention = bundle["mentions"][i]
        evidence = ""
        if proof:
            start, end = proof_spans(bundle["text"], mention)[proof]
            evidence = bundle["text"][start:end]
        result.append(
            {
                "mention_id": mention["mention_id"],
                "action": {
                    "existing": "link_existing",
                    "mention": "link_mention",
                    "new": "create_new",
                    "hold": "unresolved",
                }[action],
                "target": target_id,
                "evidence": evidence,
            }
        )
    return {"decisions": result}
