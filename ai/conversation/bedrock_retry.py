"""Bedrock 전송 오류의 분류와 제한된 지수 백오프 정책."""

import random
import time
from dataclasses import dataclass

# 인증·입력 오류나 모델 출력 검증 오류는 이 정책으로 재시도하지 않는다.
RETRYABLE_CODES = frozenset(
    {
        "ThrottlingException",
        "ServiceUnavailableException",
        "InternalServerException",
        "ModelNotReadyException",
        "ModelTimeoutException",
    }
)


def is_retryable(error):
    from botocore.exceptions import (
        ClientError,
        ConnectionClosedError,
        ConnectTimeoutError,
        EndpointConnectionError,
        ReadTimeoutError,
    )

    if isinstance(error, ClientError):
        return error.response.get("Error", {}).get("Code") in RETRYABLE_CODES
    return isinstance(
        error,
        (
            EndpointConnectionError,
            ConnectTimeoutError,
            ReadTimeoutError,
            ConnectionClosedError,
        ),
    )


@dataclass(frozen=True)
class BedrockRetryPolicy:
    # 최초 호출 포함 네 번. 지연 상한은 1초, 2초, 4초로 증가한다.
    max_attempts: int = 4
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 8.0

    def __post_init__(self):
        if (
            type(self.max_attempts) is not int
            or not 1 <= self.max_attempts <= 10
            or not 0 < self.base_delay_seconds <= self.max_delay_seconds <= 60
        ):
            raise ValueError("invalid_bedrock_retry_policy")

    def call(
        self,
        operation,
        timeout_seconds,
        *,
        sleep=time.sleep,
        clock=time.monotonic,
        uniform=random.uniform,
    ):
        from botocore.exceptions import BotoCoreError, ClientError

        if not 0 < timeout_seconds <= 120:
            raise ValueError("invalid_bedrock_retry_timeout")
        deadline = clock() + timeout_seconds
        for attempt in range(self.max_attempts):
            # 남은 시간을 전달해 각 시도의 연결/읽기 타임아웃도 줄인다.
            remaining = max(0.001, deadline - clock())
            try:
                return operation(remaining)
            except (BotoCoreError, ClientError) as error:
                if attempt + 1 == self.max_attempts or not is_retryable(error):
                    raise
                remaining = deadline - clock()
                ceiling = min(
                    self.max_delay_seconds,
                    self.base_delay_seconds * (2**attempt),
                )
                delay = uniform(0, ceiling)
                if remaining <= delay:
                    raise
                sleep(delay)
                if clock() >= deadline:
                    raise
