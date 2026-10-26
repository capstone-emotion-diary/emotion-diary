"""Chat Completions 호환 외부 API 연결. 임의의 다른 모델로 대체하지 않는다."""

from privmask.protocol import PrivacyError
from privmask.transport import post_json

from .prompts import messages_for
from .protocol import model_output, strict_json


class ConversationResponder:
    def __init__(self, settings):
        self.settings = settings

    def respond(self, turns, text, allowed):
        settings = self.settings
        endpoint = settings.model_endpoint()
        messages = messages_for(turns, text, allowed)
        for attempt in range(2):
            if (
                sum(len(item["content"]) for item in messages)
                > settings.max_prompt_chars
            ):
                raise PrivacyError("context_limit_reached", stage="generation")
            body = {
                "model": settings.model_name,
                "messages": messages,
                "max_tokens": settings.max_output_tokens,
                "stream": False,
            }
            if settings.output_mode == "json_object":
                body["response_format"] = {"type": "json_object"}
            # llama.cpp 전용 chat_template_kwargs는 외부 API에 보내지 않는다.
            result = post_json(
                endpoint,
                body,
                settings.model_api_key or None,
                timeout=settings.timeout_seconds,
            )
            try:
                choice = result["choices"][0]
                if choice.get("finish_reason") != "stop":
                    raise PrivacyError("model_output_truncated", stage="generation")
                raw = choice["message"]["content"]
                parsed = strict_json(raw)
                return model_output(parsed, allowed, settings.max_reply_chars)
            except (KeyError, IndexError, TypeError, ValueError):
                error = PrivacyError("invalid_model_response", stage="generation")
            except PrivacyError as exc:
                error = PrivacyError(exc.code, stage="generation")
            if attempt:
                raise error
            # 거부된 원문 출력이나 서버 오류 본문을 다음 프롬프트에 복사하지 않는다.
            messages[0]["content"] += (
                "\n출력이 검증에 실패했습니다. 마지막 실제 사용자 메시지에 대해 허용 토큰과 reply/action JSON 형식을 지켜 짧게 다시 답하세요."
            )
        raise PrivacyError("invalid_model_response", stage="generation")
