"""Extract displayable Korean text from a still-incomplete reply/action object."""

import json
import re

from privmask.detection import rule_mentions
from privmask.protocol import TOKEN

# Match only the top-level reply string, in either supported field order.
REPLY = re.compile(
    r'^\s*\{\s*(?:"action"\s*:\s*"(?:respond|ask_followup|offer_wrap_up)"\s*,\s*)?'
    r'"reply"\s*:\s*"((?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*)'
)
KOREAN_PROSE = re.compile(r"[가-힣\s.,!?…。！？‘’“”]+")
# A Korean syllable terminates both contact patterns. Wait for this boundary
# before releasing mixed text such as "AI랑" or "10분", even across SDK chunks.
MIXED_PROSE = re.compile(r"[^가-힣\[\]{}\ud800-\udfff]*[가-힣]")


class ReplyPreview:
    def __init__(self, emit, allowed, limit):
        self.emit = emit
        self.allowed = allowed
        self.limit = limit
        self.raw = ""
        self.sent = 0

    def feed(self, fragment):
        # The complete output is validated separately. Limit speculative parsing.
        if len(self.raw) > 6 * self.limit + 256:
            return
        self.raw += fragment
        match = REPLY.match(self.raw)
        if not match:
            return
        reply = json.loads('"' + match[1] + '"').lstrip()
        end = self.sent
        while end < len(reply):
            prose = KOREAN_PROSE.match(reply, end)
            if prose:
                end = min(prose.end(), self.limit)
            elif reply[end] == "[":
                token = TOKEN.match(reply, end)
                if (
                    not token
                    or token.group() not in self.allowed
                    or token.end() > self.limit
                ):
                    break
                end = token.end()
            else:
                mixed = MIXED_PROSE.match(reply, end)
                if (
                    not mixed
                    or mixed.end() > self.limit
                    or rule_mentions(reply[: mixed.end()], extended=True)
                ):
                    break
                end = mixed.end()
            if end >= self.limit:
                break
        # Hold trailing whitespace to match the canonical stripped final reply.
        end = len(reply[:end].rstrip())
        if end > self.sent:
            self.emit("delta", {"text": reply[self.sent : end]})
            self.sent = end

    def reset(self):
        if self.sent:
            self.emit("reset", {})
