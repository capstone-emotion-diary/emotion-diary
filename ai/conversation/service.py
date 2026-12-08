"""세션별 잠금, 이력 구성, 모델 호출과 원자적 턴 저장."""

import sqlite3
import threading
from contextlib import contextmanager

from privmask.protocol import PrivacyError, fingerprint, refs_for, tokens_in, valid_id

from .context import canonical_people, person_aliases
from .controls import memory_rules
from .indexing import preindex_saved_session
from .prompts import DEFAULT_STYLE, PROMPT_VERSION
from .protocol import (
    close_request,
    fields,
    identity_request,
    model_output,
    revision,
    style_request,
    turn_request,
)


class ConversationService:
    def __init__(self, store, responder, settings, memory=None):
        self.store = store
        self.responder = responder
        self.settings = settings
        self.memory = memory
        self._locks = {}
        self._guard = threading.Lock()

    @contextmanager
    def session_lock(self, scope, session_id):
        with self._guard:
            lock = self._locks.setdefault((scope, session_id), threading.Lock())
        if not lock.acquire(blocking=False):
            raise PrivacyError("conversation_busy")
        try:
            yield
        finally:
            lock.release()

    def create(self, scope, request):
        valid_id(scope)
        identity_request(request)
        style = request.get("style", DEFAULT_STYLE)
        # 관리형 프롬프트에 이 방식의 ARN이 없으면 대화 도중이 아니라 지금 거절한다.
        self.settings.for_style(style)
        return self.store.create(
            scope, request["request_id"], request.get("registry_id", ""), style
        )

    def view(self, scope, session_id):
        valid_id(scope)
        valid_id(session_id)
        session, _ = self.store.snapshot(scope, session_id)
        self.store.check_memory_epoch(scope, session)
        return self.store.view(scope, session_id)

    def change_style(self, scope, session_id, request):
        valid_id(scope)
        valid_id(session_id)
        style_request(request)
        with self.store.transaction() as db:
            self.store.session_row(db, scope, session_id)
        self.settings.for_style(request["style"])
        with self.session_lock(scope, session_id):
            return self.store.change_style(
                scope, session_id, request, fingerprint(request)
            )

    def turn(self, scope, session_id, request, *, emit=None):
        valid_id(scope)
        valid_id(session_id)
        # The current admission limit applies only to new turns, including after a
        # deployment lowers it. Already accepted and unresolved requests keep their identity.
        turn_request(request, 20000)
        consent = request.get("regenerate_after_attempt")
        request = {k: v for k, v in request.items() if k != "regenerate_after_attempt"}
        key = fingerprint(request)
        request_id = request["message"]["request_id"]
        session, turns = self.store.snapshot(scope, session_id)
        self.store.check_memory_epoch(scope, session)
        cached = self.cached(turns, request_id, key)
        if cached is not None:
            return cached
        with self.session_lock(scope, session_id):
            session, turns = self.store.snapshot(scope, session_id)
            self.store.check_memory_epoch(scope, session)
            cached = self.cached(turns, request_id, key)
            if cached is not None:
                return cached
            if session["status"] != "active":
                raise PrivacyError("conversation_closed")
            if session["revision"] != request["expected_revision"]:
                raise PrivacyError("stale_conversation_revision")
            if len(turns) >= self.settings.max_turns:
                raise PrivacyError("context_limit_reached")
            text = request["message"]["masked_text"]
            if len(text) > self.settings.max_message_chars:
                pending = self.store.pending_generation(scope, session_id)
                if not pending or pending["request_id"] != request_id:
                    raise PrivacyError(
                        "conversation_message_too_long", stage="request_validation"
                    )
                if pending["message"] != request["message"]:
                    raise PrivacyError("request_id_conflict")
            first_recall = next(
                (
                    i
                    for i, t in enumerate(turns)
                    if t["response"].get("memory", {}).get("sources")
                ),
                None,
            )
            if first_recall is not None:
                _, preferences = self.store.catalog_state(scope, session["registry_id"])
                if not request.get("use_memory", True) or any(
                    not r.allow for r in memory_rules(turns, text, preferences)
                ):
                    # Later replies can paraphrase recalled details even without a
                    # second retrieval. Preserve the user's account in all turns.
                    turns = turns[:first_recall] + [
                        {**t, "reply": "네."} for t in turns[first_recall:]
                    ]
            allowed = tokens_in(text)
            for turn in turns:
                allowed |= tokens_in(turn["payload"]["masked_text"])
                allowed |= tokens_in(turn["reply"])
            records, memory_status = [], "disabled"
            if (
                self.memory is not None
                and "memory_entity_refs" in request
                and request.get("use_memory", True)
            ):
                permitted = allowed | {
                    r["token"] for r in request["memory_entity_refs"]
                }
                records, memory_status = self.memory.retrieve(
                    scope,
                    session["registry_id"],
                    text,
                    turns,
                    permitted,
                    **(
                        {"person_groups": request["person_token_groups"]}
                        if request.get("person_token_groups")
                        else {}
                    ),
                )
                for record in records:
                    allowed |= tokens_in(record["masked_text"])
            model_text = text
            model_turns = turns
            aliases = person_aliases(request.get("person_token_groups", ()))
            if aliases:
                model_text = canonical_people(text, aliases)
                model_turns = [
                    {
                        **t,
                        "payload": {
                            **t["payload"],
                            "masked_text": canonical_people(
                                t["payload"]["masked_text"], aliases
                            ),
                        },
                        "reply": canonical_people(t["reply"], aliases),
                    }
                    for t in turns
                ]
                allowed |= {aliases[t] for t in allowed if t in aliases}
            style = self.store.begin_generation(
                scope, session_id, request, key, consent
            )
            try:
                options = (
                    {"memories": records}
                    if self.settings.memory_enabled and "memory_entity_refs" in request
                    else {}
                )
                if style != DEFAULT_STYLE:
                    # guided는 기존과 같은 호출을 유지한다.
                    options["style"] = style
                if emit is not None:

                    def publish(event, data):
                        self.store.check_memory_epoch(scope, session)
                        emit(event, data)

                    options["emit"] = publish
                generated = model_output(
                    self.responder.respond(model_turns, model_text, allowed, **options),
                    allowed,
                    self.settings.max_reply_chars,
                )
            except PrivacyError as exc:
                if exc.code != "bedrock_outcome_unknown" and consent is None:
                    self.store.clear_generation(scope, session_id, request_id)
                raise
            # 예기치 않은 중단·DB 저장 실패도 사전 기록을 남겨 재전송을 막는다.
            response = {
                "session_id": session_id,
                "request_id": request_id,
                "revision": session["revision"] + 1,
                "masked_reply": generated["reply"],
                "action": generated["action"],
                "allowed_entity_refs": refs_for(" ".join(sorted(allowed))),
                "response_source": "model",
            }
            if "memory_entity_refs" in request:
                response["memory"] = {
                    "status": memory_status,
                    # 제공한 후보이지 모델이 실제로 사용했다고 단정하는 근거가 아니다.
                    "sources": [
                        {
                            k: r[k]
                            for k in (
                                "source_id",
                                "session_id",
                                "request_id",
                                "recorded_at",
                            )
                        }
                        for r in records
                    ],
                }
            settings = self.settings.for_style(style)
            if settings.provider == "bedrock" and settings.bedrock_prompt_arn:
                prompt_version = settings.bedrock_prompt_arn
            elif style == DEFAULT_STYLE:
                prompt_version = PROMPT_VERSION
            else:
                prompt_version = f"{PROMPT_VERSION}+{style}"
            return self.store.commit_turn(
                scope,
                session_id,
                request,
                key,
                response,
                settings.model_identifier,
                prompt_version,
            )

    @staticmethod
    def cached(turns, request_id, key):
        for turn in turns:
            if turn["request_id"] == request_id:
                if turn["input_hash"] != key:
                    raise PrivacyError("request_id_conflict")
                return turn["response"]
        return None

    def close(self, scope, session_id, request):
        valid_id(scope)
        valid_id(session_id)
        close_request(request)
        self.store.snapshot(scope, session_id)
        with self.session_lock(scope, session_id):
            response = self.store.close(
                scope, session_id, request, fingerprint(request)
            )
            if self.settings.memory_enabled:
                preindex_saved_session(self.store, self.memory, scope, session_id)
            return response

    def exclude_memory(self, scope, session_id):
        valid_id(scope)
        valid_id(session_id)
        return (
            self.memory.exclude(scope, session_id)
            if self.memory
            else self.store.exclude_memory(scope, session_id)
        )

    def amend_memory(self, scope, session_id, request):
        valid_id(scope)
        valid_id(session_id)
        expected = {"request_id", "source_request_id", "expected_memory_revision"}
        deleting = isinstance(request, dict) and request.get("delete") is True
        fields(request, expected | ({"delete"} if deleting else {"message"}))
        valid_id(request["request_id"])
        valid_id(request["source_request_id"])
        revision(request["expected_memory_revision"])
        if not deleting:
            turn_request(
                {"expected_revision": 0, "message": request["message"]},
                self.settings.max_message_chars,
            )
            if request["message"]["request_id"] != request["request_id"]:
                raise PrivacyError("request_id_conflict")
        response = self.store.amend_memory(scope, session_id, request)
        pending = self.store.pending_memory_cleanup(
            scope, session_id, request["request_id"]
        )
        if pending and self.memory is not None:
            try:
                self.memory.delete_ids(pending)
                self.store.finish_memory_cleanup(
                    scope, session_id, request["request_id"]
                )
                pending = set()
            except Exception as exc:
                if not isinstance(
                    exc, (OSError, ImportError, sqlite3.Error)
                ) and not type(exc).__module__.startswith("psycopg"):
                    raise
        if pending:
            response = {**response, "index_cleanup_pending": True}
        if self.settings.memory_enabled:
            preindex_saved_session(self.store, self.memory, scope, session_id)
        return response
