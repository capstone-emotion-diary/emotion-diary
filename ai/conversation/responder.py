"""외부 대화 모델 연결과 공통 출력 검증. 모델을 자동 변경하지 않는다."""

import time
from dataclasses import replace

from privmask.protocol import PrivacyError
from privmask.transport import post_json

from .bedrock import converse
from .dialogue import check_dialogue_reply, dialogue_state
from .history import prepare_history
from .preview import ReplyPreview
from .prompts import GROUNDING_POLICY, MEMORY_POLICY
from .protocol import model_output, strict_json


class ConversationResponder:
    def __init__(self, settings):
        self.settings = settings

    def respond(self, turns, text, allowed, *, memories=None, emit=None):
        settings = self.settings
        settings.validate_service()
        endpoint = (
            settings.model_endpoint()
            if settings.provider == "chat_completions"
            else None
        )
        state = dialogue_state(turns, text, settings.max_reply_chars)
        response_guidance = state.guidance()
        # Direct calls already carry these policies in messages_for(). Versioned
        # Bedrock templates need the current policies in their dynamic variable.
        template_policy = GROUNDING_POLICY + "\n"
        if memories is not None:
            template_policy += MEMORY_POLICY + "\n"
        if settings.bedrock_prompt_arn:
            response_guidance = template_policy + response_guidance
        messages, response_guidance = prepare_history(
            turns, text, allowed, memories, response_guidance, settings
        )
        #  직접 호출도 관리형 호출과 같은 동적 상태·메모를 받는다.
        messages[0]["content"] += "\n" + response_guidance
        deadline = time.monotonic() + settings.timeout_seconds
        for attempt in range(2):
            if (
                sum(len(item["content"]) for item in messages)
                > settings.max_prompt_chars
            ):
                raise PrivacyError("context_limit_reached", stage="generation")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PrivacyError(
                    "conversation_generation_timeout", stage="generation"
                )
            if settings.provider == "bedrock":
                preview = (
                    ReplyPreview(emit, allowed, state.reply_chars) if emit else None
                )
                raw = converse(
                    replace(settings, timeout_seconds=remaining),
                    messages,
                    allowed=allowed,
                    response_guidance=response_guidance
                    if settings.bedrock_prompt_arn
                    else template_policy + response_guidance,
                    memories=memories,
                    **({"on_text": preview.feed} if preview else {}),
                )
            else:
                body = {
                    "model": settings.model_name,
                    "messages": messages,
                    "max_tokens": settings.max_output_tokens,
                    "stream": False,
                }
                if settings.output_mode == "json_object":
                    body["response_format"] = {"type": "json_object"}
                result = post_json(
                    endpoint,
                    body,
                    settings.model_api_key or None,
                    timeout=remaining,
                )
                try:
                    choice = result["choices"][0]
                    if choice.get("finish_reason") != "stop":
                        raise PrivacyError("model_output_truncated", stage="generation")
                    raw = choice["message"]["content"]
                except (KeyError, IndexError, TypeError):
                    raw = None
            try:
                parsed = strict_json(raw)
                value = model_output(parsed, allowed, settings.max_reply_chars)
                return check_dialogue_reply(value, state)
            except (KeyError, IndexError, TypeError, ValueError):
                error = PrivacyError("invalid_model_response", stage="generation")
            except PrivacyError as exc:
                error = PrivacyError(exc.code, stage="generation")
            if attempt:
                raise error
            if emit and settings.provider == "bedrock":
                preview.reset()
            # 거부된 원문 출력이나 서버 오류 본문을 다음 프롬프트에 복사하지 않는다.
            repair = f"출력 검증 실패({error.code}). 마지막 실제 사용자 메시지에 대해 허용 토큰과 reply/action JSON 형식, 최대 {state.max_sentences}문장과 마무리 요구를 지켜 짧게 다시 답하세요."
            if error.code == "conversation_uncertainty_lost":
                repair += (
                    " 사용자의 추정 내용을 바꿨습니다. 다음 사용자 원문 문장을 문자 그대로 따옴표 안에 인용하고, 행동·감정·의도를 덧붙이지 마세요: "
                    + str(list(state.uncertain_clauses))
                )
            elif error.code == "conversation_premature_wrap_up":
                repair += " 마무리를 제안하지 말고 지금 이야기만 받아주세요."
            elif error.code in {
                "conversation_question_budget",
                "conversation_repeated_question",
            }:
                repair += (
                    " 다시 쓸 때는 방금 들은 사실 또는 요청한 답을 담은 평서문 한 문장만 쓰고 끝내세요. "
                    "그 뒤에 감상이나 이유를 묻는 문장을 붙이지 마세요."
                )
            response_guidance += "\n" + repair
            messages[0]["content"] += "\n" + repair
        raise PrivacyError("invalid_model_response", stage="generation")
