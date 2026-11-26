"""Read a direct, first-person relationship assertion at an already resolved name."""

import json
import re
import unicodedata
from pathlib import Path

_LANGUAGE = json.loads(Path(__file__).with_name("relation-language.json").read_bytes())
_ROLES = {
    alias.replace(" ", ""): canonical
    for canonical, aliases in _LANGUAGE["roles"].items()
    for alias in aliases
}
_ROLE = (
    "(?:"
    + "|".join(
        re.escape(alias).replace(r"\ ", r"\s*")
        for alias in sorted(
            (v for variants in _LANGUAGE["roles"].values() for v in variants),
            key=len,
            reverse=True,
        )
    )
    + ")"
)
_FACT = re.compile(
    r"(^|[^가-힣A-Za-z0-9])("
    + _ROLE
    + r")(?=$|[^가-힣A-Za-z0-9]|[이가인임의도은는을를와과야였예랑한에만입])"
)
_OWNER, _END = _LANGUAGE["owner"], _LANGUAGE["ending"]
_INTRO = re.compile(_LANGUAGE["intro"])
_TOPIC = re.compile(_LANGUAGE["subject"])
_ADD = re.compile(_OWNER + "(" + _ROLE + ")" + _END)
_REPLACE = re.compile(
    _OWNER
    + "("
    + _ROLE
    + ")"
    + _LANGUAGE["contrast"]
    + _OWNER
    + "("
    + _ROLE
    + ")"
    + _END
)
_RETRACT = re.compile(_OWNER + "(" + _ROLE + ")" + _LANGUAGE["negative"])
_APPOSITIVE = re.compile(_LANGUAGE["intro"] + _OWNER + "(" + _ROLE + r")\s*")
_ENCOUNTER = re.compile(_LANGUAGE["encounter"])
_QUALIFIER = re.compile(_LANGUAGE["qualifier"])
_SELF_CORRECTION = re.compile(_LANGUAGE["selfCorrection"])
_BOUNDARY = re.compile(r"[.!?。！？;\n]")
_QUOTES = re.compile("""["'“”‘’「」『』]""")


def _normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).split())


def canonical_relation(text):
    return _ROLES.get(_normalize(text).replace(" ", ""))


def contains_relation(text, relation):
    return any(canonical_relation(m[2]) == relation for m in _FACT.finditer(text))


def without_relation(text, relation):
    return _FACT.sub(
        lambda m: m[1] if canonical_relation(m[2]) == relation else m[0], text
    )


def extract_relation(text, start, end):
    if not (0 <= start < end <= len(text)):
        return None
    left, right = text[:start], text[end:]
    # A quote can begin in an earlier sentence and still contain this name.
    if any(left.count(char) % 2 for char in ('"', "'")) or any(
        left.rfind(a) > left.rfind(b)
        for a, b in (("“", "”"), ("‘", "’"), ("「", "」"), ("『", "』"))
    ):
        return None
    before = _BOUNDARY.split(left)[-1]
    stop = _BOUNDARY.search(right)
    after = right[: stop.start()] if stop else right
    tail = right[stop.end() :] if stop else ""
    if stop and (stop[0] in "?？" or _QUALIFIER.match(tail)):
        return None
    if _QUOTES.search(before + after):
        return None
    before, after = _normalize(before), _normalize(after)
    # A self-repair immediately following the named statement can omit the name.
    # Require the whole replacement clause so a question or another subject cannot bind.
    repair = _SELF_CORRECTION.match(tail)
    if repair:
        if not _INTRO.fullmatch(before + " " if before else ""):
            return None
        subject = _TOPIC.match(after)
        original = subject and _ADD.fullmatch(after[subject.end() :])
        replacement = _ADD.fullmatch(_normalize(tail[repair.end() :]).rstrip(".!。！"))
        if not original or not replacement:
            return None
        old, new = canonical_relation(original[1]), canonical_relation(replacement[1])
        return (old, new) if old != new else None
    if _ENCOUNTER.fullmatch(after) and (m := _APPOSITIVE.fullmatch(before)):
        return "", canonical_relation(m[1])
    if not _INTRO.fullmatch(before + " " if before else ""):
        return None
    topic = _TOPIC.match(after)
    if not topic:
        return None
    statement = after[topic.end() :]
    if m := _REPLACE.fullmatch(statement):
        old, new = canonical_relation(m[1]), canonical_relation(m[2])
        return (old, new) if old != new else None
    if m := _RETRACT.fullmatch(statement):
        return canonical_relation(m[1]), ""
    if m := _ADD.fullmatch(statement):
        return "", canonical_relation(m[1])
    return None
