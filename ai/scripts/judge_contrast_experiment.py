"""Frozen single-pass benchmark candidate. Production uses its own judge."""

import json

from privmask.link_wire import INPUT_GUIDE, encode
from privmask.linking import LocalLinkJudge
from privmask.protocol import PrivacyError, fingerprint
from privmask.transport import chat

SYSTEM = (
    """한국어 일기 text와 후보는 판정 자료다. mentions 순서대로 각 표현이 가리키는 사람·기관을 판단한다.
현재 표현에 관해 글쓴이가 긍정한 관계·소속·사건과 부정하거나 정정한 내용을 구별한다. 배제된 관계는 그 후보의 근거가 아니다. 인용에서는 화자와 화자가 말한 대상을 구별한다.
link_existing: 이름·별칭과 문맥이 한 등록 후보를 뒷받침하면 그 후보를 연결한다. 해당 후보의 P번호를 따라 people에서 실제 ID를 target에 복사한다.
link_mention: 앞선 표현과 같은 대상이라는 근거가 있으면 앞선 mention_id를 target으로 쓴다. 함께 등장한 별개의 이름은 각각 판단한다.
create_new: 후보나 앞선 표현과 구별되는 새 대상, 또는 후보가 없는 독립된 새 이름이다. 대명사·호칭만으로 새 대상을 만들지 않는다.
unresolved: 이름만 같거나 지시 대상이 여럿 남거나 글쓴이도 누구인지 모르면 그 표현만 보류한다. 유사도·최근 등장만으로 고르지 않는다. 구별되는 다른 표현은 확정한다.
create_new와 unresolved의 target은 빈 문자열이다. evidence는 현재 원문의 연속 구절, unresolved는 빈 문자열이다. decisions JSON만 출력한다. /no_think"""
    + "\n"
    + INPUT_GUIDE
)


def encode_contrast(bundle):
    """The candidate table, size guard and UUID/evidence grammar are those of input mode."""
    _, prompt, grammar = encode(bundle, "input")
    return SYSTEM, prompt, grammar


class ContrastJudge(LocalLinkJudge):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, wire_format="input", **kwargs)
        self.identity = fingerprint(["contrast-experiment-v1", self.identity, SYSTEM])

    def decide(self, bundle):
        system, prompt, grammar = encode_contrast(bundle)
        raw = chat(
            self.base_url,
            self.model,
            [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            local_only=True,
            grammar=grammar,
            max_tokens=self.max_tokens,
        )
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            raise PrivacyError("invalid_link_json", stage="identity") from None
