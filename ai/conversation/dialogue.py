"""서버 상한과 사용자가 직접 지정한 한국어 답변 글자 수를 적용한다."""

import re

from .context import control_text

CHAR_LIMIT = re.compile(
    r"(?<!\d)([1-9]\d{0,4})\s*자\s*(?:이내|안|이하)로?\s*(?:답|말해|써|부탁|해\s*줘)"
)
TEMPORARY = re.compile(r"이번\s*(?:만|답변|한\s*번|턴)")


def reply_char_limit(turns, text, server_limit):
    limit = server_limit
    for index, raw in enumerate([t["payload"]["masked_text"] for t in turns] + [text]):
        value = control_text(raw)
        if index < len(turns) and TEMPORARY.search(value):
            continue
        limits = CHAR_LIMIT.findall(value)
        if limits:
            limit = min(server_limit, int(limits[-1]))
    return limit
