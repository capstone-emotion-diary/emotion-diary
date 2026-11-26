"""연락처 탐지와 전송·복원 검사에서 공유하는 원문 구간."""

import re

EMAIL = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}"
)
# 앞 경계는 숫자·영문·밑줄·+만 막는다. 파이썬 \w는 한글도 포함해 "번호는010-…"을 놓쳤다.
PHONE = re.compile(
    r"(?<![0-9A-Za-z_+])(?:\+82[ -]?10[ -]?[0-9]{4}[ -]?[0-9]{4}|01[016789][ -]?[0-9]{3,4}[ -]?[0-9]{4})(?![0-9])"
)
# 지원하는 국내 유선·인터넷·휴대전화의 점·공백·하이픈 표기.
_SEP = r"(?: ?[-.] ?| )?"
EXT_PHONE = re.compile(
    r"(?<![0-9A-Za-z_+])0(?:2|[3-6][1-5]|70|1[016789])"
    + _SEP
    + r"[0-9]{3,4}"
    + _SEP
    + r"[0-9]{4}(?![0-9])"
)


def rule_mentions(text, *, extended=False):
    found = []
    for kind, pattern in (("EMAIL", EMAIL), ("PHONE", PHONE)):
        for match in pattern.finditer(text):
            # 이메일 안의 전화번호 형태를 별도 구간으로 중복 생성하지 않는다.
            if kind == "PHONE" and any(
                a <= match.start() and match.end() <= b for _, a, b, _ in found
            ):
                continue
            found.append((kind, match.start(), match.end(), "rule"))
    if extended:
        for match in EXT_PHONE.finditer(text):
            start, end = match.span()
            if not any(start < b and a < end for _, a, b, _ in found):
                found.append(("PHONE", start, end, "ext_regex"))
    return found
