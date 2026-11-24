"""로컬 전용 모드 설정. 원문이 기기 밖으로 나가지 않도록 모델 주소는 loopback만 허용한다."""

import os
from dataclasses import dataclass

from conversation.config import ConversationSettings
from privmask.protocol import PrivacyError
from privmask.transport import check_url

DEFAULT_BASE_URL = "http://127.0.0.1:8082/v1"
DEFAULT_MODEL = "Qwen3-4B-Q4_K_M"
# ConversationResponder가 서비스 설정 검사에 요구하는 자리 값. 로컬 모드는 서버에 접속하지 않는다.
NO_SERVER_TOKEN = "local-only-no-server-token"


@dataclass(frozen=True)
class LocalOnlySettings:
    base_url: str = DEFAULT_BASE_URL
    model_name: str = DEFAULT_MODEL
    # CPU 추론은 외부 모델보다 느리므로 외부 모드 기본값(60초)보다 길게 둔다.
    timeout_seconds: float = 300
    max_output_tokens: int = 1024
    # Qwen3의 생각(thinking) 출력을 끈다. 켜 두면 답 전에 긴 추론을 써서 속도 비교가 왜곡된다.
    disable_thinking: bool = True
    # reply·action 두 필드를 문법으로 강제한다(llama-server json_schema). 끄면 JSON 객체만 강제한다.
    # 작은 모델은 필드를 자주 빠뜨려서 모든 로컬 모델에 똑같이 켠다(외부 모드의 json_schema 옵션과 같은 역할).
    output_schema: bool = True
    # 아래 상한은 외부 모드 기본값과 같게 둔다(같은 조건 비교).
    max_message_chars: int = 2000
    max_prompt_chars: int = 20000
    max_reply_chars: int = 2000

    @classmethod
    def from_environment(cls):
        values = {}
        if "LOCAL_ONLY_MODEL_BASE_URL" in os.environ:
            values["base_url"] = os.environ["LOCAL_ONLY_MODEL_BASE_URL"]
        if "LOCAL_ONLY_MODEL_NAME" in os.environ:
            values["model_name"] = os.environ["LOCAL_ONLY_MODEL_NAME"]
        if "LOCAL_ONLY_TIMEOUT_SECONDS" in os.environ:
            try:
                values["timeout_seconds"] = float(
                    os.environ["LOCAL_ONLY_TIMEOUT_SECONDS"]
                )
            except ValueError:
                raise PrivacyError("local_only_invalid_setting") from None
        if "LOCAL_ONLY_DISABLE_THINKING" in os.environ:
            flag = os.environ["LOCAL_ONLY_DISABLE_THINKING"]
            if flag not in {"true", "false"}:
                raise PrivacyError("local_only_invalid_setting")
            values["disable_thinking"] = flag == "true"
        if "LOCAL_ONLY_OUTPUT_SCHEMA" in os.environ:
            flag = os.environ["LOCAL_ONLY_OUTPUT_SCHEMA"]
            if flag not in {"true", "false"}:
                raise PrivacyError("local_only_invalid_setting")
            values["output_schema"] = flag == "true"
        return cls(**values)

    def endpoint(self):
        if not self.model_name:
            raise PrivacyError("local_only_model_not_configured")
        return check_url(self.base_url, local_only=True) + "/chat/completions"

    def conversation_settings(self):
        """외부 모드의 프롬프트 구성 코드가 읽는 설정으로 바꾼다."""
        self.endpoint()
        return ConversationSettings(
            server_token=NO_SERVER_TOKEN,
            provider="chat_completions",
            model_base_url=self.base_url,
            model_name=self.model_name,
            output_mode="json_object",
            timeout_seconds=self.timeout_seconds,
            max_output_tokens=self.max_output_tokens,
            max_message_chars=self.max_message_chars,
            max_prompt_chars=self.max_prompt_chars,
            max_reply_chars=self.max_reply_chars,
        )
