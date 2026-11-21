"""사용자가 직접 표현한 기억 사용 범위를 턴 순서대로 적용한다."""

import re
from dataclasses import dataclass

from .context import control_text, current_topic, people, topic_words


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
        return not self.topics or bool(self.topics & words)


def rule_for(text):
    text = control_text(text)
    if not re.search(r"(?:과거|기억|지난|예전|그때)", text):
        return None
    deny = re.search(r"(?:꺼내지|언급하지|참고하지|말하지).{0,8}(?:마|말아)", text)
    allow = re.search(
        r"(?:참고해도|사용해도|다시\s*(?:참고|사용|기억)|허용할|꺼내도|기억해줘)", text
    )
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


def memory_rules(turns, text):
    rules = []
    for position, value in enumerate(
        [t["payload"]["masked_text"] for t in turns] + [text]
    ):
        if position < len(turns) and re.search(
            r"이번\s*(?:답변|한\s*번|턴)", control_text(value)
        ):
            continue
        rule = rule_for(value)
        if rule:
            rules.append(rule)
    return rules


def memory_allowed(source, rules):
    allowed = True
    for rule in rules:
        if rule.matches(source):
            allowed = rule.allow
    return allowed
