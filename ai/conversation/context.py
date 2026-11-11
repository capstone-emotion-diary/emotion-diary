"""현재 사용자 발언에서 검색할 인물과 주제를 보수적으로 정한다."""

import re

from privmask.protocol import TOKEN, tokens_in

GENERAL = {
    "않",
    "없",
    "있",
    "아니",
    "했",
    "하는",
    "했던",
    "같아",
    "모르",
    "모른",
    "때문",
    "필요",
    "기록",
    "추가",
    "특별",
    "상태",
    "내용",
    "정도",
    "상황",
    "말하",
    "말할",
    "말해",
    "말했",
    "알아",
    "사실",
    "정확",
    "실제",
    "모두",
    "오늘",
    "내일",
    "어제",
    "지난주",
    "이번",
    "다음",
    "나는",
    "내가",
    "우리",
    "친구",
    "사람",
    "그때",
    "그냥",
    "조금",
    "정말",
    "너무",
    "다시",
    "아직",
    "말씀",
    "이야기",
    "생각",
    "마음",
    "기분",
    "걱정",
    "느낌",
    "어떻게",
    "무엇",
    "무슨",
    "알려",
    "말해",
    "기억",
    "확인",
    "정리",
    "답변",
    "질문",
    "준비",
}


def people(text):
    return {t for t in tokens_in(text) if t.startswith("[PERSON_")}


def active_people(text, turns):
    corrected = re.search(r"\[PERSON_\d+\].{0,12}아니라\s*(\[PERSON_\d+\])", text)
    if corrected:
        return {corrected.group(1)}
    explicit = people(text)
    if explicit:
        return explicit
    # 복원 이름을 추측하지 않는다. 최근 사용자가 직접 말한 토큰만 이어받는다.
    for turn in reversed(turns[-8:]):
        previous = turn["payload"]["masked_text"]
        corrected = re.search(
            r"\[PERSON_\d+\].{0,12}아니라\s*(\[PERSON_\d+\])", previous
        )
        if corrected:
            return {corrected.group(1)}
        explicit = people(previous)
        if explicit:
            return explicit
    return set()


def topic_words(text):
    words = re.findall(r"[가-힣]{2,}|[a-zA-Z]{3,}", TOKEN.sub(" ", text).lower())
    result = {
        re.sub(
            r"(?:했어|했는데|했지만|이었다|였어|했고|할게|하는|했던|하기|에서|에게|으로|까지|처럼|은|는|이|가|을|를|도)$",
            "",
            w,
        )
        for w in words
        if not any(w.startswith(g) for g in GENERAL)
    }
    return {word for word in result if len(word) >= 2}


def topic_overlap(first, second):
    return any(
        a == b or (len(a) >= 2 and len(b) >= 2 and a[:2] == b[:2])
        for a in topic_words(first)
        for b in topic_words(second)
    )


def retrieval_query(text, turns):
    if re.search(r"^(?:이제부터|앞으로|짧은\s*존댓말|두\s*문장|지금은\s*조언)", text):
        return None
    if re.search(
        r"(?:지금까지|중간\s*확인|마지막으로|오늘.*(?:정리해|확인해))", text
    ) and not re.search(r"(?:지난|예전|그때)", text):
        return None
    # 짧은 지시어는 현재 인물과 마지막 사용자 사건을 함께 검색한다.
    if len(topic_words(text)) < 2 and turns:
        for turn in reversed(turns[-4:]):
            previous = turn["payload"]["masked_text"]
            if len(topic_words(previous)) >= 2:
                return previous + "\n" + text
    return text
