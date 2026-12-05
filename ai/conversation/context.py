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


def control_text(text):
    # Quoted speech is evidence, not a request to change the conversation.
    return re.sub(r"""["'“‘][^"'”’\n]*["'”’]""", "", text)


TOPIC_SWITCH = re.compile(
    r"(?:그|이)\s*(?:얘기|얘긴|이야기|주제)(?:는|은|를)?\s*(?:됐고|말고|그만하고|여기까지(?:\s*하고)?)"
    r"|(?:다른\s*(?:얘기|이야기|주제)(?:로|를)?\s*(?:할게|할래|하자|해볼래|넘어가자|바꿔줘))"
)


def current_topic(text):
    """Only the explicitly introduced topic can seed cross-session retrieval."""
    matches = list(TOPIC_SWITCH.finditer(control_text(text)))
    if matches:
        return control_text(text)[matches[-1].end() :].strip(" ,.!?")
    return text


def person_aliases(groups):
    return {token: group[0] for group in groups for token in group}


def canonical_people(text, aliases):
    return TOKEN.sub(lambda match: aliases.get(match[0], match[0]), text)


def active_people(text, turns):
    current = current_topic(text)
    if current != text:
        return people(current)
    corrected = re.search(r"\[PERSON_\d+\].{0,12}아니라\s*(\[PERSON_\d+\])", text)
    if corrected:
        return {corrected.group(1)}
    explicit = people(text)
    if explicit:
        return explicit
    # 복원 이름을 추측하지 않는다. 최근 사용자가 직접 말한 토큰만 이어받는다.
    for turn in reversed(turns[-8:]):
        previous = turn["payload"]["masked_text"]
        current = current_topic(previous)
        if current != previous:
            return people(current)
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
    prefixes = {word[:2] for word in topic_words(first)}
    return bool(prefixes) and any(word[:2] in prefixes for word in topic_words(second))


def retrieval_query(text, turns):
    current = current_topic(text)
    if current != text:
        return current if len(topic_words(current)) >= 2 else None
    if re.fullmatch(r"(?:응|응응|그래|네)[.!…\s]*", text.strip()) and turns:
        last = turns[-1]
        if re.search(
            r"(?:지난|예전|기억|기록).{0,50}(?:볼까|볼까요|찾아줄까|떠올려\s*볼래)",
            last["reply"],
        ):
            # Use the user's own subject for retrieval, not a model-invented fact.
            return current_topic(last["payload"]["masked_text"]) or None
    if re.fullmatch(
        r"(?:응|응응|그래|네|맞아|그렇구나|그냥\s*들어\s*줘|질문\s*없이\s*들어\s*줘)[.!…\s]*",
        text.strip(),
    ):
        return None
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
            if current_topic(previous) != previous:
                previous = current_topic(previous)
                return previous + "\n" + text if topic_words(previous) else text
            if len(topic_words(previous)) >= 2:
                return previous + "\n" + text
    return text
