"""인증된 마스킹 메시지로만 현재 대화를 진행하는 FastAPI 경로."""

import hmac
import sqlite3
import threading

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from privmask.protocol import PrivacyError, valid_id

from .config import ConversationSettings
from .diary import DiaryService
from .memory import LazyConversationMemory
from .protocol import strict_json
from .responder import ConversationResponder
from .service import ConversationService
from .store import ConversationStore


class ConversationRuntime:
    def __init__(self, settings: ConversationSettings):
        self.settings = settings
        self._service = None
        self._lock = threading.Lock()

    def authenticate(self, header):
        self.settings.validate_service()
        expected = ("Bearer " + self.settings.server_token).encode("utf-8")
        if not hmac.compare_digest(header.encode("utf-8"), expected):
            raise PrivacyError("unauthorized")

    def service(self):
        with self._lock:
            if self._service is None:
                valid_id(self.settings.scope)
                store = ConversationStore(self.settings.database)
                self._service = ConversationService(
                    store,
                    ConversationResponder(self.settings),
                    self.settings,
                    LazyConversationMemory(store, self.settings)
                    if self.settings.memory_enabled
                    else None,
                )
            return self._service

    def dispatch(self, operation, session_id, body):
        service = self.service()
        scope = self.settings.scope
        if operation == "create":
            return service.create(scope, body)
        if operation == "view":
            return service.view(scope, session_id)
        if operation == "turn":
            return service.turn(scope, session_id, body)
        if operation == "exclude_memory":
            return service.exclude_memory(scope, session_id)
        if operation == "amend_memory":
            return service.amend_memory(scope, session_id, body)
        if operation == "view_diary":
            return DiaryService(service.store, self.settings, service.memory).view(
                scope, session_id
            )
        if operation in {"draft", "edit_draft", "confirm_diary"}:
            return DiaryService(service.store, self.settings, service.memory).execute(
                scope, session_id, operation, body
            )
        return service.close(scope, session_id, body)


def failure(exc):
    if exc.code == "unauthorized":
        status = 401
    elif exc.code == "conversation_not_found":
        status = 404
    elif exc.code in {
        "conversation_not_configured",
        "conversation_model_not_configured",
    }:
        status = 503
    elif exc.code in {
        "request_id_conflict",
        "conversation_closed",
        "stale_conversation_revision",
        "conversation_busy",
        "bedrock_outcome_unknown",
        "conversation_memory_changed_start_new_session",
        "memory_source_must_be_closed",
        "stale_regeneration_attempt",
        "stale_memory_revision",
        "stale_diary_revision",
        "diary_already_confirmed",
    }:
        status = 409
    elif exc.code in {
        "invalid_body_size",
        "context_limit_reached",
        "conversation_message_too_long",
    }:
        status = 413
    elif exc.code.startswith("http_") or exc.stage == "generation":
        status = 502
    else:
        status = 422
    content = exc.details()
    if exc.code == "bedrock_outcome_unknown":
        content.update(
            status="outcome_unknown",
            automatic_retry=False,
            duplicate_cost_possible=True,
            message="응답을 받지 못했습니다. 다시 생성하면 추가 비용이 발생할 수 있습니다.",
            next="세션을 조회하고 재생성이 필요하면 현재 attempt에 명시적으로 동의하세요.",
        )
    return JSONResponse(status_code=status, content=content)


def conversation_router(runtime):
    router = APIRouter()

    async def invoke(request, operation, session_id=None):
        try:
            runtime.authenticate(request.headers.get("Authorization", ""))
            if session_id is not None:
                valid_id(session_id)
            body = None
            if operation not in {"view", "exclude_memory", "view_diary"}:
                if request.headers.get("Transfer-Encoding"):
                    return JSONResponse(
                        status_code=400,
                        content={"error": "unsupported_transfer_encoding"},
                    )
                length = request.headers.get("Content-Length")
                if length is not None and not 0 < int(length) <= 200000:
                    raise PrivacyError("invalid_body_size")
                data = bytearray()
                async for chunk in request.stream():
                    if len(data) + len(chunk) > 200000:
                        raise PrivacyError("invalid_body_size")
                    data.extend(chunk)
                body = strict_json(data)
            result = await run_in_threadpool(
                runtime.dispatch, operation, session_id, body
            )
            return JSONResponse(content=result)
        except PrivacyError as exc:
            return failure(exc)
        except (ValueError, UnicodeError, ClientDisconnect):
            return JSONResponse(status_code=400, content={"error": "invalid_json"})
        except (OSError, sqlite3.Error):
            return JSONResponse(
                status_code=503, content={"error": "service_unavailable"}
            )
        except Exception:
            return JSONResponse(status_code=500, content={"error": "internal_error"})

    @router.post("/v1/conversations")
    async def create(request: Request):
        return await invoke(request, "create")

    @router.get("/v1/conversations/{session_id}")
    async def view(session_id: str, request: Request):
        return await invoke(request, "view", session_id)

    @router.post("/v1/conversations/{session_id}/turns")
    async def turn(session_id: str, request: Request):
        return await invoke(request, "turn", session_id)

    @router.post("/v1/conversations/{session_id}/close")
    async def close(session_id: str, request: Request):
        return await invoke(request, "close", session_id)

    @router.delete("/v1/conversations/{session_id}/memory")
    async def exclude_memory(session_id: str, request: Request):
        return await invoke(request, "exclude_memory", session_id)

    @router.post("/v1/conversations/{session_id}/memory/amendments")
    async def amend_memory(session_id: str, request: Request):
        return await invoke(request, "amend_memory", session_id)

    @router.post("/v1/conversations/{session_id}/diary-draft")
    async def draft(session_id: str, request: Request):
        return await invoke(request, "draft", session_id)

    @router.get("/v1/conversations/{session_id}/diary-draft")
    async def view_diary(session_id: str, request: Request):
        return await invoke(request, "view_diary", session_id)

    @router.patch("/v1/conversations/{session_id}/diary-draft")
    async def edit_draft(session_id: str, request: Request):
        return await invoke(request, "edit_draft", session_id)

    @router.post("/v1/conversations/{session_id}/diary-draft/confirm")
    async def confirm_diary(session_id: str, request: Request):
        return await invoke(request, "confirm_diary", session_id)

    return router
