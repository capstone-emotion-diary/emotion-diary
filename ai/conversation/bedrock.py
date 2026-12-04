"""AWS Converse 연결. 인증은 SDK에 맡기고 오류의 원문은 반환하지 않는다."""

import json
import logging
import time

from privmask.protocol import PrivacyError, canonical_json

from .bedrock_retry import BedrockRetryPolicy, outcome_unknown
from .prompts import policy_for

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {
            "type": "string",
            "description": "사용자에게 전달할 완결된 답변 본문. 작성 요청이면 그대로 사용할 최종 문구를 담는다.",
        },
        "action": {
            "type": "string",
            "enum": ["respond", "ask_followup", "offer_wrap_up"],
        },
    },
    "required": ["reply", "action"],
    "additionalProperties": False,
}


def _log_usage(metadata):
    usage = metadata.get("usage", {})
    logging.getLogger("uvicorn.error").info(
        "bedrock_usage input_tokens=%s output_tokens=%s cache_write_tokens=%s "
        "cache_read_tokens=%s latency_ms=%s",
        usage.get("inputTokens"),
        usage.get("outputTokens"),
        usage.get("cacheWriteInputTokens", 0),
        usage.get("cacheReadInputTokens", 0),
        metadata.get("metrics", {}).get("latencyMs"),
    )


def _stream_text(stream, on_text, deadline):
    from botocore.exceptions import BotoCoreError, ClientError

    parts = []
    started = False
    stop = None
    try:
        for event in stream:
            if time.monotonic() >= deadline or any(
                k.endswith("Exception") for k in event
            ):
                raise PrivacyError("bedrock_outcome_unknown", stage="generation")
            if "messageStart" in event and not started:
                started = event["messageStart"]["role"] == "assistant"
                if started:
                    continue
            elif started and stop is None and "contentBlockDelta" in event:
                delta = event["contentBlockDelta"]["delta"]
                if set(delta) == {"text"} and isinstance(delta["text"], str):
                    parts.append(delta["text"])
                    on_text(delta["text"])
                    continue
            elif started and stop is None and "contentBlockStop" in event:
                continue
            elif started and stop is None and "contentBlockStart" in event:
                if event["contentBlockStart"]["start"] == {}:
                    continue
            elif started and stop is None and "messageStop" in event:
                stop = event["messageStop"]["stopReason"]
                continue
            elif "metadata" in event:
                _log_usage(event["metadata"])
                continue
            raise PrivacyError("invalid_model_response", stage="generation")
    except (BotoCoreError, ClientError, OSError):
        # Once streaming has begun, never silently run a second paid generation.
        raise PrivacyError("bedrock_outcome_unknown", stage="generation") from None
    except (KeyError, TypeError):
        raise PrivacyError("invalid_model_response", stage="generation") from None
    finally:
        stream.close()
    if stop is None:
        raise PrivacyError("bedrock_outcome_unknown", stage="generation")
    if stop != "end_turn":
        raise PrivacyError("model_output_truncated", stage="generation")
    return "".join(parts)


def _direct_system(model_id, system, conversation_style):
    # Other direct models may reject cachePoint. The app defaults to Sonnet 4.6.
    if conversation_style is not None and model_id.endswith(
        "anthropic.claude-sonnet-4-6"
    ):
        policy = policy_for(conversation_style)
        if system.startswith(policy + "\n"):
            return [
                {"text": policy},
                {"cachePoint": {"type": "default"}},
                {"text": system[len(policy) :]},
            ]
    return [{"text": system}]


def converse(
    settings,
    messages,
    *,
    allowed=(),
    response_guidance="",
    memories=None,
    conversation_style=None,
    on_text=None,
):
    if not settings.bedrock_region or not settings.model_identifier:
        raise PrivacyError("conversation_model_not_configured")
    try:
        import boto3
        from botocore.config import Config
        from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
    except ImportError:
        raise PrivacyError("conversation_model_not_configured") from None

    def invoke(remaining):
        deadline = time.monotonic() + remaining
        # SDK 기본 인증을 사용하고 자체 정책과 SDK 재시도의 중첩을 막는다.
        client = boto3.session.Session().client(
            "bedrock-runtime",
            region_name=settings.bedrock_region,
            config=Config(
                connect_timeout=min(10, remaining / 2),
                # JSON 스키마 최초 컴파일에는 최대 약 90초가 걸릴 수 있다.
                read_timeout=(
                    remaining
                    if settings.bedrock_output_mode == "json_schema"
                    else remaining / 2
                ),
                retries={"total_max_attempts": 1, "mode": "standard"},
            ),
        )
        try:
            body = {
                "modelId": settings.model_identifier,
                "messages": [
                    {"role": item["role"], "content": [{"text": item["content"]}]}
                    for item in messages[1:]
                ],
            }
            if settings.bedrock_prompt_arn:
                # AWS 템플릿의 첫 user 뒤에 나머지 세션 이력을 순서대로 붙인다.
                first = body["messages"].pop(0)
                body["promptVariables"] = {
                    "first_user_message": {"text": first["content"][0]["text"]},
                    "allowed_tokens": {"text": canonical_json(sorted(allowed))},
                    "response_guidance": {
                        "text": response_guidance or "기본 대화 정책을 따르세요."
                    },
                }
                if (
                    memories is not None
                    or settings.memory_enabled
                    or settings.bedrock_prompt_memory_context
                ):
                    from .memory import memory_context

                    body["promptVariables"]["memory_context"] = {
                        "text": memory_context(memories or [])
                    }
            else:
                body["system"] = _direct_system(
                    settings.model_identifier,
                    messages[0]["content"],
                    conversation_style,
                )
                body["inferenceConfig"] = {"maxTokens": settings.max_output_tokens}
            if settings.bedrock_output_mode == "json_schema":
                body["outputConfig"] = {
                    "textFormat": {
                        "type": "json_schema",
                        "structure": {
                            "jsonSchema": {
                                "name": "diary_conversation",
                                # Preserve reply before action in the schema sent to the model.
                                "schema": json.dumps(
                                    OUTPUT_SCHEMA, separators=(",", ":")
                                ),
                            }
                        },
                    }
                }
            if on_text is not None:
                stream = client.converse_stream(**body)["stream"]
                return _stream_text(stream, on_text, deadline)
            response = client.converse(**body)
            _log_usage(response)
            return response
        except (BotoCoreError, ClientError) as exc:
            if outcome_unknown(exc):
                raise PrivacyError(
                    "bedrock_outcome_unknown", stage="generation"
                ) from None
            raise
        finally:
            client.close()

    try:
        result = BedrockRetryPolicy().call(invoke, settings.timeout_seconds)
    except NoCredentialsError:
        raise PrivacyError("conversation_model_not_configured") from None
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        safe_code = {
            "AccessDeniedException": "bedrock_access_denied",
            "ThrottlingException": "bedrock_throttled",
            "ValidationException": "bedrock_invalid_request",
            "ResourceNotFoundException": "bedrock_model_not_found",
        }.get(code, "bedrock_request_failed")
        raise PrivacyError(safe_code, stage="generation") from None
    except BotoCoreError:
        raise PrivacyError("bedrock_request_failed", stage="generation") from None

    if on_text is not None:
        return result
    try:
        if result["stopReason"] != "end_turn":
            raise PrivacyError("model_output_truncated", stage="generation")
        message = result["output"]["message"]
        blocks = message["content"]
        if message["role"] != "assistant" or not blocks:
            raise ValueError
        if any(set(block) != {"text"} for block in blocks):
            raise ValueError
        return "".join(block["text"] for block in blocks)
    except (KeyError, TypeError, ValueError):
        raise PrivacyError("invalid_model_response", stage="generation") from None
