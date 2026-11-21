"""외부 대화 모델 연결과 공통 출력 검증. 모델을 자동 변경하지 않는다."""

import time
from dataclasses import replace

from privmask.protocol import PrivacyError
from privmask.transport import post_json

from .bedrock import converse
from .dialogue import reply_char_limit
from .history import prepare_history
from .preview import ReplyPreview
from .prompts import FLOW_POLICY, GROUNDING_POLICY, MEMORY_POLICY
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
        char_limit = reply_char_limit(turns, text, settings.max_reply_chars)
        response_guidance = f"이번 답변의 reply는 공백 포함 최대 {char_limit}자다."
        # Direct calls already carry these policies in messages_for(). Versioned
        # Bedrock templates need the current policies in their dynamic variable.
        if settings.bedrock_prompt_arn:
            policies = [FLOW_POLICY, GROUNDING_POLICY]
            if memories is not None:
                policies.append(MEMORY_POLICY)
            response_guidance = "\n".join([*policies, response_guidance])
        messages, response_guidance = prepare_history(
            turns, text, allowed, memories, response_guidance, settings
        )
        # 직접 호출의 system에도 글자 수 제한과 발췌 메모를 포함한다.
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
                preview = ReplyPreview(emit, allowed, char_limit) if emit else None
                raw = converse(
                    replace(settings, timeout_seconds=remaining),
                    messages,
                    allowed=allowed,
                    response_guidance=response_guidance,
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
                if len(value["reply"]) > char_limit:
                    raise PrivacyError("conversation_reply_length", stage="generation")
                return value
            except (KeyError, IndexError, TypeError, ValueError):
                error = PrivacyError("invalid_model_response", stage="generation")
            except PrivacyError as exc:
                error = PrivacyError(exc.code, stage="generation")
            if attempt:
                raise error
            if emit and settings.provider == "bedrock":
                preview.reset()
            # 거부된 원문 출력이나 서버 오류 본문을 다음 프롬프트에 복사하지 않는다.
            repair = f"출력 검증 실패({error.code}). 허용 토큰과 reply/action JSON 형식을 지키고 reply는 공백 포함 {char_limit}자 이내로 다시 답하세요."
            response_guidance += "\n" + repair
            messages[0]["content"] += "\n" + repair
        raise PrivacyError("invalid_model_response", stage="generation")
