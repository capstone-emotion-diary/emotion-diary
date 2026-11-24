"""사용자가 직접 표현한 기억 사용 범위를 턴 순서대로 적용한다."""

import re
from dataclasses import dataclass

from .context import control_text, current_topic, people, topic_words

DENY = re.compile(
    r"(?:꺼내지|언급하지|참고하지|말하지)\s*(?:말아(?:\s*줘요?|\s*주세요)?|말고|마세요|마요|마)"
)
QUOTES = re.compile(r"""“[^”]*”|‘[^’]*’|"[^"\n]*"|'[^'\n]*'""")
DURABLE = re.compile(r"앞으로|계속해서|다음\s*대화(?:부터|에도|에서)|영구|다시는")
ONE_TURN = re.compile(r"이번\s*(?:답변|한\s*번|턴)")


def wrapping_up(text):
    value = current_topic(control_text(text))
    return bool(
        re.search(
            r"(?:여기까지(?:\s*(?:할게|하자|할래|마무리하자|마무리해\s*줘))?(?=[.!?…\s]*$)|"
            r"(?:대화|얘기|이야기)(?:를|는)?\s*(?:마무리해|마칠게|끝낼게|마치고\s*싶|끝내고\s*싶)|"
            r"^(?:(?:오늘은?|이제)\s*)?(?:마무리해|마칠게|끝낼게|그만\s*(?:얘기할|이야기할|할게)))",
            value.strip(),
        )
    )


@dataclass(frozen=True)
class MemoryRule:
    allow: bool
    persons: frozenset
    topics: frozenset

    def matches(self, source):
        if self.persons and not self.persons.intersection(
            source.get("context_people", [])
        ):
            return False
        words = topic_words(source["masked_text"])
        return not self.topics or any(
            word.startswith(topic) for topic in self.topics for word in words
        )


def rule_for(text):
    text = control_text(text)
    if not (re.search(r"(?:과거|기억|지난|예전|그때)", text) or DURABLE.search(text)):
        return None
    deny = DENY.search(text)
    allow = re.search(r"(?:참고해도|사용해도|다시\s*(?:참고|사용)|허용할|꺼내도)", text)
    if not deny and not allow:
        return None
    # '괜찮지만 ... 꺼내지 마'에서는 마지막 명시 요청을 우선한다.
    allowed = bool(allow and (not deny or allow.start() > deny.start()))
    marker = allow if allowed else deny
    subject = re.split(r"[,，]|지만", text[: marker.start()])[-1]
    words = topic_words(subject) - {
        "과거",
        "기록",
        "남은",
        "대화",
        "앞으로",
        "이번",
        "이제",
        "이후",
        "사용",
        "참고",
    }
    return MemoryRule(allowed, frozenset(people(text)), frozenset(words))


def clauses(text):
    """Return literal spans. Quoted punctuation and words never set a boundary."""
    view = QUOTES.sub(lambda m: " " * len(m[0]), text)
    ends = {
        m.end() for m in re.finditer(r"(?<!\d)[.!?…,，\n]+|[.!?…,，\n]+(?!\d)", view)
    }
    ends.update(m.end() for m in DENY.finditer(view) if view[m.end() :].startswith(" "))
    start = 0
    for end in sorted(ends | {len(text)}):
        part = text[start:end].strip()
        if part and part.strip(".,!…?，"):
            yield part
        start = end


def rule_events(text):
    if rule_for(text) is not None:
        for part in clauses(text):
            rule = rule_for(part)
            if rule is not None:
                yield part, rule


def durable_rules(text):
    return [
        rule
        for part, rule in rule_events(text)
        if DURABLE.search(control_text(part))
        and not ONE_TURN.search(control_text(part))
    ]


def memory_rules(turns, text, persisted=()):
    events = list(persisted)
    for turn in turns:
        for part, rule in rule_events(turn["payload"]["masked_text"]):
            if not ONE_TURN.search(control_text(part)):
                events.append((turn.get("created_at", ""), rule))
    rules = [rule for _, rule in sorted(events, key=lambda pair: pair[0])]
    return rules + [rule for _, rule in rule_events(text)]


def memory_allowed(source, rules):
    allowed = True
    for rule in rules:
        if rule.matches(source):
            allowed = rule.allow
    return allowed


def narrative_text(text):
    """Keep the user's other sentences when a turn also changes memory permissions."""
    if rule_for(text) is None:
        return text
    return " ".join(part for part in clauses(text) if rule_for(part) is None)
