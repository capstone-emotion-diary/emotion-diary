"""인증된 마스킹 메시지로만 현재 대화를 진행하는 FastAPI 경로."""

import asyncio
import hmac
import json
import sqlite3
import threading

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from privmask.protocol import PrivacyError, valid_id

from .account_tokens import AccountTokens
from .archive import DiaryArchive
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
        self.accounts = AccountTokens(settings) if settings.auth_jwks_url else None
        self._service = None
        self._lock = threading.Lock()
        self.streaming_turns = set()

    def authenticate(self, header):
        self.settings.validate_service()
        expected = ("Bearer " + self.settings.server_token).encode("utf-8")
        if len(self.settings.server_token) >= 16 and hmac.compare_digest(
            header.encode("utf-8"), expected
        ):
            scope = valid_id(self.settings.scope)
            if scope.startswith("account_"):
                raise PrivacyError("conversation_not_configured")
            return scope
        if self.accounts:
            return self.accounts.scope(header)
        raise PrivacyError("unauthorized")

    def service(self):
        with self._lock:
            if self._service is None:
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

    def require_session(self, scope, session_id):
        store = self.service().store
        with store.transaction() as db:
            store.session_row(db, scope, session_id)

    def dispatch(self, operation, session_id, body, *, scope=None):
        if operation == "limits":
            return {
                "max_original_code_points": 2000,
                "max_masked_code_points": self.settings.max_message_chars,
            }
        service = self.service()
        scope = self.settings.scope if scope is None else scope
        if operation == "create":
            return service.create(scope, body)
        if operation == "view":
            return service.view(scope, session_id)
        if operation == "change_style":
            return service.change_style(scope, session_id, body)
        if operation == "turn":
            return service.turn(scope, session_id, body)
        if operation == "memory_details":
            return service.store.memory_details(scope, session_id, body)
        if operation == "exclude_memory":
            return service.exclude_memory(scope, session_id)
        if operation == "amend_memory":
            return service.amend_memory(scope, session_id, body)
        if operation in {"view_diary", "view_diary_sources"}:
            return DiaryService(service.store, self.settings, service.memory).view(
                scope, session_id, with_sources=operation == "view_diary_sources"
            )
        if operation in {
            "archive_list",
            "archive_view",
            "archive_edit",
            "archive_delete",
        }:
            archive = DiaryArchive(service.store, service.memory)
            if operation == "archive_list":
                return archive.list(scope)
            if operation == "archive_view":
                return archive.view(scope, session_id)
            if operation == "archive_edit":
                return archive.edit(scope, session_id, body)
            return archive.delete(scope, session_id, body)
        if operation == "generate_diary":
            with service.session_lock(scope, session_id):
                return DiaryService(
                    service.store, self.settings, service.memory
                ).execute(scope, session_id, operation, body)
        if operation in {"draft", "edit_draft", "confirm_diary"}:
            return DiaryService(service.store, self.settings, service.memory).execute(
                scope, session_id, operation, body
            )
        return service.close(scope, session_id, body)


def failure(exc):
    if exc.code == "unauthorized":
        status = 401
    elif exc.code == "forbidden":
        status = 403
    elif exc.code in {"conversation_not_found", "diary_entry_not_found"}:
        status = 404
    elif exc.code in {
        "conversation_not_configured",
        "auth_unavailable",
        "conversation_model_not_configured",
        "conversation_style_not_configured",
    }:
        status = 503
    elif exc.code in {
        "request_id_conflict",
        "conversation_closed",
        "stale_conversation_revision",
        "stale_conversation_style",
        "conversation_busy",
        "bedrock_outcome_unknown",
        "conversation_memory_changed_start_new_session",
        "memory_source_must_be_closed",
        "stale_regeneration_attempt",
        "stale_memory_revision",
        "stale_diary_revision",
        "diary_already_confirmed",
        "diary_registry_mismatch",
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

    async def stream_turn(scope, session_id, body):
        loop = asyncio.get_running_loop()
        queue = asyncio.Queue()
        disconnected = threading.Event()

        def emit(event, data):
            # At most two length-limited previews. A slow reader must not hold
            # the session lock or the Bedrock connection while the turn commits.
            if not disconnected.is_set():
                loop.call_soon_threadsafe(queue.put_nowait, (event, data))

        def generate():
            try:
                result = runtime.service().turn(scope, session_id, body, emit=emit)
                emit("done", result)
            except PrivacyError as exc:
                emit("error", json.loads(failure(exc).body))
            except (OSError, sqlite3.Error):
                emit("error", {"error": "service_unavailable"})
            except Exception:
                emit("error", {"error": "internal_error"})

        task = asyncio.create_task(run_in_threadpool(generate))
        runtime.streaming_turns.add(task)
        task.add_done_callback(runtime.streaming_turns.discard)
        try:
            while True:
                event, data = await queue.get()
                yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
                if event in {"done", "error"}:
                    return
        finally:
            disconnected.set()

    async def invoke(request, operation, session_id=None):
        try:
            scope = await run_in_threadpool(
                runtime.authenticate, request.headers.get("Authorization", "")
            )
            if session_id is not None:
                valid_id(session_id)
            body = (
                request.query_params.get("request_id")
                if operation == "memory_details"
                else None
            )
            if operation not in {
                "limits",
                "view",
                "exclude_memory",
                "view_diary",
                "archive_list",
                "archive_view",
                "view_diary_sources",
                "memory_details",
            }:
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
            if operation == "stream_turn":
                # Resolve ownership before sending 200 and the first SSE frame.
                await run_in_threadpool(runtime.require_session, scope, session_id)
                if runtime.settings.provider != "bedrock":
                    return JSONResponse(
                        status_code=501, content={"error": "streaming_not_supported"}
                    )
                return StreamingResponse(
                    stream_turn(scope, session_id, body),
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-store, no-transform",
                        "X-Accel-Buffering": "no",
                    },
                )
            result = await run_in_threadpool(
                runtime.dispatch, operation, session_id, body, scope=scope
            )
            return JSONResponse(
                content=result,
                headers={"Cache-Control": "no-store"}
                if operation.startswith("archive_") or operation == "memory_details"
                else None,
            )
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

    @router.get("/v1/conversations/limits")
    async def limits(request: Request):
        return await invoke(request, "limits")

    @router.get("/v1/conversations/{session_id}")
    async def view(session_id: str, request: Request):
        return await invoke(request, "view", session_id)

    @router.patch("/v1/conversations/{session_id}/style")
    async def change_style(session_id: str, request: Request):
        return await invoke(request, "change_style", session_id)

    @router.post("/v1/conversations/{session_id}/turns")
    async def turn(session_id: str, request: Request):
        return await invoke(request, "turn", session_id)

    @router.post("/v1/conversations/{session_id}/turns/stream")
    async def streamed_turn(session_id: str, request: Request):
        return await invoke(request, "stream_turn", session_id)

    @router.post("/v1/conversations/{session_id}/close")
    async def close(session_id: str, request: Request):
        return await invoke(request, "close", session_id)

    @router.get("/v1/conversations/{session_id}/memory")
    async def memory_details(session_id: str, request: Request):
        return await invoke(request, "memory_details", session_id)

    @router.delete("/v1/conversations/{session_id}/memory")
    async def exclude_memory(session_id: str, request: Request):
        return await invoke(request, "exclude_memory", session_id)

    @router.post("/v1/conversations/{session_id}/memory/amendments")
    async def amend_memory(session_id: str, request: Request):
        return await invoke(request, "amend_memory", session_id)

    @router.post("/v1/conversations/{session_id}/diary-draft")
    async def draft(session_id: str, request: Request):
        return await invoke(request, "draft", session_id)

    @router.post("/v1/conversations/{session_id}/diary-generate")
    async def generate_diary(session_id: str, request: Request):
        return await invoke(request, "generate_diary", session_id)

    @router.get("/v1/conversations/{session_id}/diary-draft")
    async def view_diary(session_id: str, request: Request):
        return await invoke(request, "view_diary", session_id)

    @router.get("/v1/conversations/{session_id}/diary-draft/sources")
    async def diary_sources(session_id: str, request: Request):
        return await invoke(request, "view_diary_sources", session_id)

    @router.patch("/v1/conversations/{session_id}/diary-draft")
    async def edit_draft(session_id: str, request: Request):
        return await invoke(request, "edit_draft", session_id)

    @router.post("/v1/conversations/{session_id}/diary-draft/confirm")
    async def confirm_diary(session_id: str, request: Request):
        return await invoke(request, "confirm_diary", session_id)

    @router.get("/v1/diaries")
    async def archive_list(request: Request):
        return await invoke(request, "archive_list")

    @router.get("/v1/diaries/{entry_id}")
    async def archive_view(entry_id: str, request: Request):
        return await invoke(request, "archive_view", entry_id)

    @router.patch("/v1/diaries/{entry_id}")
    async def archive_edit(entry_id: str, request: Request):
        return await invoke(request, "archive_edit", entry_id)

    @router.delete("/v1/diaries/{entry_id}")
    async def archive_delete(entry_id: str, request: Request):
        return await invoke(request, "archive_delete", entry_id)

    return router
