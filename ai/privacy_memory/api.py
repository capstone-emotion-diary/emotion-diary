"""치환된 기록만 받는 FastAPI 경로와 지연 초기화 설정."""

import hmac
import json
import os
import sqlite3
import threading
from dataclasses import dataclass

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from privmask.protocol import PrivacyError, valid_id, validate_payload

from .memory import HTTPEmbedder, MemoryService, ModelResponder


@dataclass(frozen=True)
class MemorySettings:
    token: str = ""
    scope: str = "demo"
    database: str = "data/privacy/memory.sqlite3"
    e5_directory: str = ""
    embedding_url: str = ""
    embedding_model: str = ""
    embedding_key: str = ""
    response_url: str = ""
    response_model: str = "Qwen3-1.7B-Q8_0"
    response_key: str = ""

    @classmethod
    def from_environment(cls):
        return cls(
            token=os.environ.get("PRIVMASK_SERVER_TOKEN", ""),
            scope=os.environ.get("PRIVMASK_SERVER_SCOPE", "demo"),
            database=os.environ.get(
                "PRIVMASK_MEMORY_DB", "data/privacy/memory.sqlite3"
            ),
            e5_directory=os.environ.get("PRIVMASK_E5_DIR", ""),
            embedding_url=os.environ.get("PRIVMASK_EMBED_URL", ""),
            embedding_model=os.environ.get("PRIVMASK_EMBED_MODEL", ""),
            embedding_key=os.environ.get("PRIVMASK_EMBED_KEY", ""),
            response_url=os.environ.get("PRIVMASK_RESPONSE_URL", ""),
            response_model=os.environ.get("PRIVMASK_RESPONSE_MODEL", "Qwen3-1.7B-Q8_0"),
            response_key=os.environ.get("PRIVMASK_RESPONSE_KEY", ""),
        )


class MemoryRuntime:
    def __init__(self, settings: MemorySettings):
        self.settings = settings
        self._service = None
        self._lock = threading.Lock()

    def authenticate(self, header: str):
        # Internal single-scope service only. Account access tokens cannot
        # select or impersonate the legacy registry.
        if len(self.settings.token) < 16:
            raise PrivacyError("memory_not_configured")
        if self.settings.scope.startswith("account_"):
            raise PrivacyError("memory_not_configured")
        expected = ("Bearer " + self.settings.token).encode("utf-8")
        if not hmac.compare_digest(header.encode("utf-8"), expected):
            raise PrivacyError("unauthorized")

    def service(self) -> MemoryService:
        # 모델·DB가 없는 기본 Compose에서도 기존 /health는 계속 동작한다.
        with self._lock:
            if self._service is not None:
                return self._service
            settings = self.settings
            if (
                len(settings.token) < 16
                or not settings.response_url
                or not settings.response_model
                or bool(settings.e5_directory) == bool(settings.embedding_url)
                or (settings.embedding_url and not settings.embedding_model)
            ):
                raise PrivacyError("memory_not_configured")
            valid_id(settings.scope)
            responder = ModelResponder(
                settings.response_url,
                settings.response_model,
                settings.response_key or None,
            )
            if settings.e5_directory:
                from .semantic import E5Embedder

                embedder = E5Embedder(settings.e5_directory)
            else:
                embedder = HTTPEmbedder(
                    settings.embedding_url,
                    settings.embedding_model,
                    settings.embedding_key or None,
                )
            self._service = MemoryService(settings.database, embedder, responder)
            return self._service

    def handle(self, payload):
        validate_payload(payload)
        return self.service().handle(self.settings.scope, payload)


def error_response(status: int, code: str, stage: str | None = None):
    body = {"error": code}
    if stage:
        body["stage"] = stage
    return JSONResponse(status_code=status, content=body)


def memory_router(runtime: MemoryRuntime) -> APIRouter:
    router = APIRouter()

    @router.post("/v1/memory")
    async def memory(request: Request):
        try:
            runtime.authenticate(request.headers.get("Authorization", ""))
            if request.headers.get("Transfer-Encoding"):
                return error_response(400, "unsupported_transfer_encoding")
            length = request.headers.get("Content-Length")
            if length is not None and not 0 < int(length) <= 200000:
                return error_response(413, "invalid_body_size")
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > 200000:
                    return error_response(413, "invalid_body_size")
                body.extend(chunk)
            if not body:
                return error_response(400, "invalid_json")
            payload = json.loads(body)
            result = await run_in_threadpool(runtime.handle, payload)
            return JSONResponse(content=result)
        except PrivacyError as exc:
            if exc.code == "unauthorized":
                status = 401
            elif exc.code == "memory_not_configured":
                status = 503
            elif exc.code == "request_id_conflict":
                status = 409
            elif exc.code.startswith("http_"):
                status = 502
            else:
                status = 422
            return error_response(status, exc.code, exc.stage)
        except (ValueError, UnicodeError, ClientDisconnect):
            return error_response(400, "invalid_json")
        except (OSError, sqlite3.Error):
            return error_response(503, "service_unavailable")
        except Exception:
            # 원문·인증값·외부 모델 오류 본문을 HTTP 오류에 복사하지 않는다.
            return error_response(500, "internal_error")

    return router
