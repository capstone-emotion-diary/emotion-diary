"""외부 모드와 같은 프롬프트로 로컬 LLM을 호출한다. 모델 호출 부분만 다르다."""

import re
import time

from conversation.protocol import ACTIONS, fields, strict_json
from conversation.responder import ConversationResponder
from privmask.protocol import PrivacyError
from privmask.transport import post_json

# 생각 모드를 끄지 못한 모델이 앞에 붙이는 추론 블록. 답변 JSON만 남긴다.
THINK_BLOCK = re.compile(r"\A\s*<think>.*?</think>\s*", re.DOTALL)
# llama-server가 문법으로 강제하는 출력 형식
OUTPUT_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "schema": {
            "type": "object",
            "properties": {
                "reply": {"type": "string"},
                "action": {"type": "string", "enum": sorted(ACTIONS)},
            },
            "required": ["reply", "action"],
            "additionalProperties": False,
        }
    },
}


def local_output(value, max_reply_chars):
    """외부 모드의 model_output과 같은 형식 검사.

    로컬 모드는 원문을 그대로 다루므로 마스킹 토큰 허용 목록과 연락처 거절 검사는 하지 않는다.
    """
    try:
        fields(value, {"reply", "action"})
    except PrivacyError:
        raise PrivacyError("invalid_model_response", stage="generation") from None
    reply = value["reply"]
    if not isinstance(reply, str) or not reply.strip() or len(reply) > max_reply_chars:
        raise PrivacyError("invalid_conversation_reply", stage="generation")
    if not isinstance(value["action"], str) or value["action"] not in ACTIONS:
        raise PrivacyError("invalid_conversation_action", stage="generation")
    try:
        echoed = strict_json(reply)
    except (ValueError, TypeError):
        echoed = None
    if isinstance(echoed, (dict, list)):
        raise PrivacyError("conversation_json_echo", stage="generation")
    return {"reply": reply.strip(), "action": value["action"]}


def call_metrics(result, elapsed_ms, attempt):
    """호출 한 번의 측정값. 원문·답변 내용은 담지 않는다."""
    metrics = {"attempt": attempt, "elapsed_ms": round(elapsed_ms, 1)}
    usage = result.get("usage") if isinstance(result, dict) else None
    if isinstance(usage, dict):
        for key in ("prompt_tokens", "completion_tokens"):
            if isinstance(usage.get(key), int):
                metrics[key] = usage[key]
    # llama-server가 돌려주는 단계별 시간(프롬프트 처리·생성)과 초당 생성 토큰 수
    timings = result.get("timings") if isinstance(result, dict) else None
    if isinstance(timings, dict):
        for key in ("prompt_ms", "predicted_ms", "predicted_per_second"):
            if isinstance(timings.get(key), (int, float)):
                metrics[key] = round(float(timings[key]), 2)
    return metrics


class LocalOnlyResponder(ConversationResponder):
    """respond()·compose_diary()는 외부 모드 코드를 그대로 쓰고 _generate만 바꾼다."""

    def __init__(self, local_settings):
        super().__init__(local_settings.conversation_settings())
        self.local = local_settings
        # 마지막 respond()/compose_diary() 동안의 모델 호출 측정값
        self.calls = []

    def respond(self, turns, text, allowed, *, memories=None, emit=None):
        self.calls = []
        return super().respond(turns, text, allowed, memories=memories, emit=emit)

    def compose_diary(self, sources):
        self.calls = []
        return super().compose_diary(sources)

    def _generate(
        self,
        messages,
        allowed,
        response_guidance,
        char_limit,
        memories=None,
        emit=None,
        *,
        deadline=None,
    ):
        settings = self.settings
        endpoint = self.local.endpoint()
        if deadline is None:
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
            body = {
                "model": settings.model_name,
                "messages": messages,
                "max_tokens": settings.max_output_tokens,
                "stream": False,
                "response_format": OUTPUT_SCHEMA
                if self.local.output_schema
                else {"type": "json_object"},
            }
            if self.local.disable_thinking:
                body["chat_template_kwargs"] = {"enable_thinking": False}
            started = time.perf_counter()
            result = post_json(endpoint, body, None, timeout=remaining, local_only=True)
            self.calls.append(
                call_metrics(result, (time.perf_counter() - started) * 1000, attempt)
            )
            try:
                choice = result["choices"][0]
                if choice.get("finish_reason") != "stop":
                    raise PrivacyError("model_output_truncated", stage="generation")
                raw = THINK_BLOCK.sub("", choice["message"]["content"])
            except (KeyError, IndexError, TypeError):
                raw = None
            try:
                value = local_output(strict_json(raw), settings.max_reply_chars)
                if len(value["reply"]) > char_limit:
                    raise PrivacyError("conversation_reply_length", stage="generation")
                return value
            except (KeyError, IndexError, TypeError, ValueError):
                error = PrivacyError("invalid_model_response", stage="generation")
            except PrivacyError as exc:
                error = PrivacyError(exc.code, stage="generation")
            if attempt:
                raise error
            # 외부 모드와 같은 한 번의 형식 재요청. 거부된 출력은 프롬프트에 복사하지 않는다.
            repair = f"출력 검증 실패({error.code}). reply/action JSON 형식을 지키고 reply는 공백 포함 {char_limit}자 이내로 다시 답하세요."
            response_guidance += "\n" + repair
            messages[0]["content"] += "\n" + repair
        raise PrivacyError("invalid_model_response", stage="generation")
