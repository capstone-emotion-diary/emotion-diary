"""Select short verbatim local observations before the bounded E5/Qwen calls."""

import re
import unicodedata

# Skip complete quotations so reported speech stays attached to its speaker.
BOUNDARY = re.compile(
    r"""“[^”]*”|‘[^’]*’|"[^"\n]*"|'[^'\n]*'|(?P<gap>(?<=[.!?。！？])\s+|\n+)"""
)
DEPENDENT = re.compile(
    r"^(?:그건|그게|그분|그때|그 사람|걔|하지만|다만|실은)|아니라|잘못 말"
)


def observation_context(text, start, end):
    spans = []
    left = 0
    for boundary in BOUNDARY.finditer(text):
        if boundary["gap"] is None:
            continue
        spans.append((left, boundary.start()))
        left = boundary.end()
    spans.append((left, len(text)))
    for i, (left, right) in enumerate(spans):
        if left <= start < end <= right:
            first = i
            while first and DEPENDENT.search(text[slice(*spans[first])].strip()):
                first -= 1
            left = spans[first][0]
            for next_start, next_end in spans[i + 1 :]:
                if not DEPENDENT.search(text[next_start:next_end].strip()):
                    break
                right = next_end
            excerpt = text[left:right].strip()
            return excerpt if len(excerpt) <= 200 else ""
    return ""


def word_pairs(text):
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).lower())
    return {word[i : i + 2] for word in words for i in range(len(word) - 1)}


def relevant_contexts(contexts, query):
    unique = list(dict.fromkeys(c for c in contexts if c))
    cues = word_pairs(query)
    # Newest first on ties. Many repetitions of one event occupy only one slot.
    ranked = sorted(unique, key=lambda c: len(cues & word_pairs(c)), reverse=True)
    selected = []
    remaining = 200
    for excerpt in ranked:
        if len(excerpt) <= remaining:
            selected.append(excerpt)
            remaining -= len(excerpt)
            if len(selected) == 2:
                break
    return selected
