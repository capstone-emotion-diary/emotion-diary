"""외부 모델·저장소 설정. 설정 오류가 기존 서버 기동을 막지 않는다."""

import ipaddress
import os
from dataclasses import dataclass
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
    model_base_url: str = ""
    model_name: str = ""
    model_api_key: str = ""
    output_mode: str = "json_object"
    timeout_seconds: float = 60
    max_output_tokens: int = 1024
    max_message_chars: int = 2000
    max_prompt_chars: int = 20000
    max_reply_chars: int = 2000
    max_turns: int = 20
    configuration_error: bool = False

    @classmethod
    def from_environment(cls):
        values = {
            "provider": os.environ.get("CONVERSATION_PROVIDER", "chat_completions"),
            "bedrock_region": os.environ.get("CONVERSATION_BEDROCK_REGION")
            or os.environ.get("AWS_REGION")
            or os.environ.get("AWS_DEFAULT_REGION", ""),
            "server_token": os.environ.get("CONVERSATION_SERVER_TOKEN")
            or os.environ.get("PRIVMASK_SERVER_TOKEN", ""),
            "scope": os.environ.get("CONVERSATION_SERVER_SCOPE")
            or os.environ.get("PRIVMASK_SERVER_SCOPE", "demo"),
            "database": os.environ.get("CONVERSATION_DB_PATH")
            or "data/conversation/sessions.sqlite3",
            "model_base_url": os.environ.get("CONVERSATION_MODEL_BASE_URL", ""),
            "model_name": os.environ.get("CONVERSATION_MODEL_NAME", ""),
            "model_api_key": os.environ.get("CONVERSATION_MODEL_API_KEY", ""),
            "output_mode": os.environ.get("CONVERSATION_OUTPUT_MODE", "json_object"),
        }
        limits = {
            "timeout_seconds": ("CONVERSATION_TIMEOUT_SECONDS", 60, 1, 120),
            "max_output_tokens": ("CONVERSATION_MAX_OUTPUT_TOKENS", 1024, 64, 8192),
            "max_message_chars": ("CONVERSATION_MAX_MESSAGE_CHARS", 2000, 1, 20000),
            "max_prompt_chars": ("CONVERSATION_MAX_PROMPT_CHARS", 20000, 1000, 200000),
            "max_reply_chars": ("CONVERSATION_MAX_REPLY_CHARS", 2000, 1, 20000),
            "max_turns": ("CONVERSATION_MAX_TURNS", 20, 1, 100),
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
        if values["output_mode"] not in {"json_object", "prompt"}:
            values["configuration_error"] = True
        return cls(**values)

    def validate_service(self):
        if self.configuration_error or len(self.server_token) < 16 or not self.database:
            raise PrivacyError("conversation_not_configured")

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
