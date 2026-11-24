"""Keep an event and its user corrections together at the model boundary."""

import re
from collections import defaultdict

from privmask.protocol import fingerprint

from .context import control_text, people, topic_words
from .controls import QUOTES, narrative_text

PAST_REFERENCE = re.compile(r"지난|예전|그때|기억")
RECALL_REQUEST = re.compile(
    r"기억해\s*줘|떠올려\s*줘|알려\s*줘|(?:였|했|었|였던가)(?:지|더라)?\s*[?？]\s*$"
)
CORRECTION = re.compile(r"정정|아니라|잘못\s*말|실수로\s*말")
RECONSIDER = re.compile(
    r"(?:다시\s*보|보니|확인해\s*보|알고\s*보)|^아[,， ]+.*(?:였|이었)(?:네|어|다)"
)
VALUE_KIND = re.compile(
    r"([월화수목금토일])요일|(?:\d+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s*(권|곡|개|명|장|시|분|번|년|월|일)"
)


def asks_for_recall(text):
    text = control_text(text).strip()
    return bool(
        RECALL_REQUEST.search(text)
        or (
            PAST_REFERENCE.search(text)
            and text.endswith(("?", "？", "더라", "였지", "했지", "었지"))
        )
    )


def correction_groups(sources):
    groups = {}
    by_session = defaultdict(list)
    prior_topics = defaultdict(list)
    ordered = sorted(
        sources,
        key=lambda s: (s.get("recorded_at", ""), s["session_id"], s["turn_index"]),
    )
    for row in ordered:
        sid = row["session_id"]
        key = row["source_id"]
        text = control_text(row["masked_text"])
        words = {w[:2] for w in topic_words(text)} - {"정정", "지난", "예전"}
        kinds = {
            "요일" if match[1] else match[2] for match in VALUE_KIND.finditer(text)
        }
        refs = people(text)
        if row.get("source_kind") != "confirmed_diary" and (
            CORRECTION.search(text) or RECONSIDER.search(text)
        ):
            previous = by_session[sid]
            # Across sessions require explicit reference and distinctive shared content.
            candidates = previous
            if PAST_REFERENCE.search(text):
                candidates = list(
                    {r[0]: r for w in words for r in prior_topics[w]}.values()
                )
            matches = defaultdict(list)
            for old_key, old_words, old_refs, old_sid, old_kinds in candidates:
                overlap = len(words & old_words)
                if refs and old_refs and refs.isdisjoint(old_refs):
                    continue
                if old_sid != sid and overlap < 2:
                    continue
                score = overlap * 2 + len(kinds & old_kinds)
                if score:
                    matches[score].append(old_key)
            anchor = None
            if matches:
                leaders = matches[max(matches)]
                if len({tuple(groups.get(k, [k])) for k in leaders}) == 1:
                    anchor = leaders[-1]
                else:
                    # Conflicting possible referents: do not surface any as settled facts.
                    for leader in leaders:
                        for member in groups.get(leader, [leader]):
                            groups[member] = []
                    groups[key] = []
                    continue
            chain = groups.get(anchor, [anchor]) if anchor is not None else []
            chain = [*chain, key]
            for member in chain:
                groups[member] = chain
        item = (key, words, refs, sid, kinds)
        by_session[sid].append(item)
        for word in words:
            prior_topics[word].append(item)
    return groups


def diary_excerpts(text):
    """Preserve exact spans, including qualifiers, quotations and decimal points."""
    view = QUOTES.sub(lambda m: " " * len(m[0]), text)
    ends = [
        m.end()
        for m in re.finditer(
            r"(?:[.!?。！？]+(?=\s|$)|\n+|(?<=[고며데])[，,]\s*(?=(?:아침|오전|오후|저녁|밤|다음\s*날)))",
            view,
        )
    ]
    start = 0
    last_start = 0
    spans = []
    for end in [*ends, len(text)]:
        part = text[start:end].strip()
        if part:
            dependent = re.match(
                r"(?:하지만|그러나|다만|그건|그게|그것|확실하|아니|실은|아직|정정)",
                part,
            )
            if spans and dependent:
                spans[-1] = text[last_start:end].strip()
            else:
                last_start = start
                spans.append(part)
        start = end
    return spans


def diary_units(parent, text):
    excerpts = diary_excerpts(text)
    for i, part in enumerate(excerpts):
        yield (parent if len(excerpts) == 1 else fingerprint([parent, i, part])), part


def recallable_text(text):
    text = narrative_text(text)
    if "?" in text or "？" in text:
        # A question isn't an assertion, wherever it appears in the turn.
        return " ".join(
            part for part in diary_excerpts(text) if not part.endswith(("?", "？"))
        )
    return text
