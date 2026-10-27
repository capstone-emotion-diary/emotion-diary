"""AWS Converse 연결. 인증은 SDK에 맡기고 오류의 원문은 반환하지 않는다."""

from privmask.protocol import PrivacyError

from .bedrock_retry import BedrockRetryPolicy, outcome_unknown


def converse(settings, messages):
    if not settings.bedrock_region or not settings.model_name:
        raise PrivacyError("conversation_model_not_configured")
    try:
        import boto3
        from botocore.config import Config
        from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
    except ImportError:
        raise PrivacyError("conversation_model_not_configured") from None

    def invoke(remaining):
        # SDK 기본 인증을 사용하고 자체 정책과 SDK 재시도의 중첩을 막는다.
        client = boto3.session.Session().client(
            "bedrock-runtime",
            region_name=settings.bedrock_region,
            config=Config(
                connect_timeout=min(10, remaining / 2),
                read_timeout=remaining / 2,
                retries={"total_max_attempts": 1, "mode": "standard"},
            ),
        )
        try:
            return client.converse(
                modelId=settings.model_name,
                system=[{"text": messages[0]["content"]}],
                messages=[
                    {"role": item["role"], "content": [{"text": item["content"]}]}
                    for item in messages[1:]
                ],
                inferenceConfig={"maxTokens": settings.max_output_tokens},
            )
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
