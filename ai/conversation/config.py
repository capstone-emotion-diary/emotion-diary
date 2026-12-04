"""외부 모델·저장소 설정. 설정 오류가 기존 서버 기동을 막지 않는다."""

import ipaddress
import os
import re
from dataclasses import dataclass, replace
from urllib.parse import urlsplit

from privmask.protocol import PrivacyError
from privmask.transport import check_url


@dataclass(frozen=True)
class ConversationSettings:
    server_token: str = ""
    scope: str = "demo"
    database: str = "data/conversation/sessions.sqlite3"
    provider: str = "chat_completions"
    bedrock_region: str = ""
    bedrock_prompt_arn: str = ""
    bedrock_policy_digest: str = ""
    # 대화 방식별 관리형 프롬프트 버전 ARN. guided는 bedrock_prompt_arn을 쓴다.
    bedrock_prompt_arn_listening: str = ""
    bedrock_prompt_arn_comforting: str = ""
    bedrock_output_mode: str = "prompt"
    bedrock_prompt_memory_context: bool = False
    model_base_url: str = ""
    model_name: str = ""
    model_api_key: str = ""
    output_mode: str = "json_object"
    timeout_seconds: float = 60
    max_output_tokens: int = 1024
    max_message_chars: int = 2000
    max_prompt_chars: int = 20000
    max_reply_chars: int = 2000
    max_turns: int = 100
    context_compaction_enabled: bool = True
    context_recent_turns: int = 6
    context_note_chars: int = 6000
    memory_enabled: bool = False
    memory_e5_directory: str = ""
    memory_e5_file: str = "model_qint8_avx512_vnni.onnx"
    memory_e5_device: str = "cpu"
    memory_postgres_dsn: str = ""
    memory_sqlite_binary: bool = True
    memory_min_similarity: float = 0.84
    configuration_error: bool = False
    auth_jwks_url: str = ""
    auth_issuer: str = "emotion-diary-accounts"
    auth_audience: str = "emotion-diary-ai"

    @classmethod
    def from_environment(cls):
        memory_device = os.environ.get("CONVERSATION_MEMORY_E5_DEVICE", "cpu")
        values = {
            "auth_jwks_url": os.environ.get("AUTH_JWKS_URL", ""),
            "auth_issuer": os.environ.get("AUTH_ISSUER", "emotion-diary-accounts"),
            "auth_audience": os.environ.get("AUTH_AUDIENCE", "emotion-diary-ai"),
            "provider": os.environ.get("CONVERSATION_PROVIDER", "chat_completions"),
            "bedrock_region": os.environ.get("CONVERSATION_BEDROCK_REGION")
            or os.environ.get("AWS_REGION")
            or os.environ.get("AWS_DEFAULT_REGION", ""),
            "bedrock_output_mode": os.environ.get(
                "CONVERSATION_BEDROCK_OUTPUT_MODE", "prompt"
            ),
            "bedrock_prompt_arn": os.environ.get("CONVERSATION_BEDROCK_PROMPT_ARN", ""),
            "bedrock_policy_digest": os.environ.get(
                "CONVERSATION_BEDROCK_POLICY_DIGEST", ""
            ),
            "bedrock_prompt_arn_listening": os.environ.get(
                "CONVERSATION_BEDROCK_PROMPT_ARN_LISTENING", ""
            ),
            "bedrock_prompt_arn_comforting": os.environ.get(
                "CONVERSATION_BEDROCK_PROMPT_ARN_COMFORTING", ""
            ),
            "bedrock_prompt_memory_context": os.environ.get(
                "CONVERSATION_BEDROCK_PROMPT_MEMORY_CONTEXT", "false"
            )
            == "true",
            "server_token": os.environ.get("CONVERSATION_SERVER_TOKEN")
            or (
                ""
                if os.environ.get("AUTH_JWKS_URL")
                else os.environ.get("PRIVMASK_SERVER_TOKEN", "")
            ),
            "scope": os.environ.get("CONVERSATION_SERVER_SCOPE")
            or os.environ.get("PRIVMASK_SERVER_SCOPE", "demo"),
            "database": os.environ.get("CONVERSATION_DB_PATH")
            or "data/conversation/sessions.sqlite3",
            "model_base_url": os.environ.get("CONVERSATION_MODEL_BASE_URL", ""),
            "model_name": os.environ.get("CONVERSATION_MODEL_NAME", ""),
            "model_api_key": os.environ.get("CONVERSATION_MODEL_API_KEY", ""),
            "output_mode": os.environ.get("CONVERSATION_OUTPUT_MODE", "json_object"),
            "memory_enabled": os.environ.get("CONVERSATION_MEMORY_ENABLED", "false")
            == "true",
            "context_compaction_enabled": os.environ.get(
                "CONVERSATION_CONTEXT_COMPACTION", "true"
            )
            == "true",
            "memory_e5_file": os.environ.get("CONVERSATION_MEMORY_E5_FILE")
            or (
                "model.onnx"
                if memory_device in {"directml", "cuda"}
                else cls.memory_e5_file
            ),
            "memory_e5_device": memory_device,
            "memory_e5_directory": os.environ.get("CONVERSATION_MEMORY_E5_DIR", ""),
            "memory_sqlite_binary": os.environ.get(
                "CONVERSATION_MEMORY_SQLITE_BINARY", "true"
            )
            == "true",
            "memory_postgres_dsn": os.environ.get(
                "CONVERSATION_MEMORY_POSTGRES_DSN", ""
            ),
        }
        limits = {
            "timeout_seconds": ("CONVERSATION_TIMEOUT_SECONDS", 60, 1, 120),
            "max_output_tokens": ("CONVERSATION_MAX_OUTPUT_TOKENS", 1024, 64, 8192),
            "max_message_chars": ("CONVERSATION_MAX_MESSAGE_CHARS", 2000, 1, 20000),
            "max_prompt_chars": ("CONVERSATION_MAX_PROMPT_CHARS", 20000, 1000, 200000),
            "max_reply_chars": ("CONVERSATION_MAX_REPLY_CHARS", 2000, 1, 20000),
            "max_turns": ("CONVERSATION_MAX_TURNS", 100, 1, 1000),
            "context_recent_turns": ("CONVERSATION_CONTEXT_RECENT_TURNS", 6, 1, 20),
            "context_note_chars": ("CONVERSATION_CONTEXT_NOTE_CHARS", 6000, 0, 50000),
        }
        for field, (variable, default, lower, upper) in limits.items():
            try:
                value = int(os.environ.get(variable, str(default)))
                if not lower <= value <= upper:
                    raise ValueError
                values[field] = value
            except ValueError:
                values["configuration_error"] = True
        if values["provider"] not in {"chat_completions", "bedrock"}:
            values["configuration_error"] = True
        if memory_device not in {"cpu", "directml", "cuda"}:
            values["configuration_error"] = True
        try:
            values["memory_min_similarity"] = float(
                os.environ.get("CONVERSATION_MEMORY_MIN_SIMILARITY", "0.84")
            )
            if not 0 <= values["memory_min_similarity"] <= 1:
                raise ValueError
        except ValueError:
            values["configuration_error"] = True
        if os.environ.get("CONVERSATION_MEMORY_ENABLED", "false") not in {
            "true",
            "false",
        }:
            values["configuration_error"] = True
        if os.environ.get("CONVERSATION_MEMORY_SQLITE_BINARY", "true") not in {
            "true",
            "false",
        }:
            values["configuration_error"] = True
        if os.environ.get("CONVERSATION_CONTEXT_COMPACTION", "true") not in {
            "true",
            "false",
        }:
            values["configuration_error"] = True
        if values["bedrock_output_mode"] not in {"prompt", "json_schema"}:
            values["configuration_error"] = True
        if values["output_mode"] not in {"json_object", "prompt"}:
            values["configuration_error"] = True
        return cls(**values)

    def validate_service(self):
        if (
            self.configuration_error
            or not self.database
            or not (len(self.server_token) >= 16 or self.auth_jwks_url)
        ):
            raise PrivacyError("conversation_not_configured")
        if self.provider == "bedrock" and self.bedrock_prompt_arn:
            # guided ARN은 필수, 방식별 ARN은 설정한 것만 검사한다.
            arns = [self.bedrock_prompt_arn] + [
                arn
                for arn in (
                    self.bedrock_prompt_arn_listening,
                    self.bedrock_prompt_arn_comforting,
                )
                if arn
            ]
            for arn in arns:
                match = re.fullmatch(
                    r"arn:aws(?:-cn|-us-gov)?:bedrock:([a-z0-9-]+):[0-9]{12}:"
                    r"prompt/[A-Za-z0-9]{10}:[1-9][0-9]{0,4}",
                    arn,
                )
                if not match or match[1] != self.bedrock_region:
                    raise PrivacyError("conversation_model_not_configured")

    def for_style(self, style):
        """대화 방식에 맞는 설정. 관리형 프롬프트는 방식별 ARN으로 바꾼다.

        관리형 템플릿은 방식별 지침을 고정 문장으로 담으므로, 해당 방식의 ARN이 없으면
        다른 방식의 프롬프트로 대신 부르지 않고 거절한다. 직접 호출은 설정을 그대로 쓴다.
        """
        from .prompts import flow_policy

        flow_policy(style)
        if style == "guided" or not (
            self.provider == "bedrock" and self.bedrock_prompt_arn
        ):
            return self
        arn = getattr(self, f"bedrock_prompt_arn_{style}")
        if not arn:
            raise PrivacyError("conversation_style_not_configured")
        return replace(self, bedrock_prompt_arn=arn)

    @property
    def model_identifier(self):
        if self.provider == "bedrock" and self.bedrock_prompt_arn:
            return self.bedrock_prompt_arn
        return self.model_name

    def model_endpoint(self):
        self.validate_service()
        if not self.model_base_url or not self.model_name:
            raise PrivacyError("conversation_model_not_configured")
        base = check_url(self.model_base_url)
        parsed = urlsplit(base)
        try:
            local = ipaddress.ip_address(parsed.hostname).is_loopback
        except ValueError:
            local = parsed.hostname == "localhost"
        if not local and (parsed.scheme != "https" or not self.model_api_key):
            raise PrivacyError("conversation_model_not_configured")
        return base + "/chat/completions"
