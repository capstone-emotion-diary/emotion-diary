"""로컬 확정 요청만 전송하고, 세션별 송신 이력으로 응답을 복원한다."""

import json
import urllib.error
import urllib.request
import uuid

from privacy_memory.memory import validate_generated
from privmask.protocol import (
    REMOTE_ERRORS,
    TOKEN,
    PrivacyError,
    canonical_json,
    refs_for,
    valid_id,
)
from privmask.transport import NoRedirect, check_url

from .protocol import ACTIONS, fields, revision, strict_json

SAFE_ERRORS = REMOTE_ERRORS | {
    "memory_source_not_found",
    "stale_memory_revision",
    "conversation_sentence_limit",
    "conversation_wrap_up_question",
    "conversation_repeated_question",
    "bedrock_outcome_unknown",
    "stale_regeneration_attempt",
    "invalid_regeneration_attempt",
    "bedrock_access_denied",
    "bedrock_throttled",
    "bedrock_invalid_request",
    "bedrock_model_not_found",
    "bedrock_request_failed",
    "conversation_not_configured",
    "conversation_model_not_configured",
    "conversation_not_found",
    "conversation_closed",
    "conversation_busy",
    "stale_conversation_revision",
    "invalid_revision",
    "invalid_conversation_fields",
    "context_limit_reached",
    "conversation_message_too_long",
    "invalid_conversation_reply",
    "invalid_conversation_action",
    "conversation_json_echo",
    "conversation_multiple_questions",
    "conversation_memory_changed_start_new_session",
    "memory_source_must_be_closed",
}


class ConversationClient:
    def __init__(self, engine, server, token):
        self.engine = engine
        self.store = engine.store
        self.scope = engine.scope
        self.server = check_url(server)
        self.token = token
        if not isinstance(token, str) or len(token) < 16:
            raise PrivacyError("missing_server_token")
        self.store.db.executescript("""
            CREATE TABLE IF NOT EXISTS chat_registries(
                scope TEXT PRIMARY KEY,registry_id TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS chat_links(
                scope TEXT NOT NULL,server TEXT NOT NULL,session_id TEXT NOT NULL,
                creation_id TEXT NOT NULL,revision INTEGER NOT NULL,status TEXT NOT NULL,
                bindings TEXT NOT NULL,close_body TEXT,close_response TEXT,
                PRIMARY KEY(scope,server,session_id),UNIQUE(scope,server,creation_id));
            CREATE TABLE IF NOT EXISTS chat_outbox(
                scope TEXT NOT NULL,server TEXT NOT NULL,session_id TEXT NOT NULL,
                request_id TEXT NOT NULL,body TEXT NOT NULL,bindings TEXT NOT NULL,
                response TEXT,PRIMARY KEY(scope,server,session_id,request_id),
                FOREIGN KEY(scope,server,session_id) REFERENCES chat_links(scope,server,session_id));
        """)
        with self.store.transaction():
            self.store.db.execute(
                "INSERT OR IGNORE INTO chat_registries VALUES (?,?)",
                (self.scope, uuid.uuid4().hex),
            )
            self.registry_id = self.store.db.execute(
                "SELECT registry_id FROM chat_registries WHERE scope=?", (self.scope,)
            ).fetchone()[0]

    def request(self, method, path, body=None):
        raw = canonical_json(body).encode("utf-8") if body is not None else None
        headers = {
            "Authorization": "Bearer " + self.token,
            "Content-Type": "application/json; charset=utf-8",
        }
        request = urllib.request.Request(
            self.server + path, data=raw, headers=headers, method=method
        )
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect()
        )
        try:
            with opener.open(request, timeout=260) as response:
                data = response.read(2_000_001)
            if len(data) > 2_000_000:
                raise PrivacyError("http_response_too_large")
            result = strict_json(data)
            if not isinstance(result, dict):
                raise PrivacyError("invalid_http_json")
            return result
        except urllib.error.HTTPError as exc:
            code = "http_status_" + str(exc.code)
            try:
                data = exc.read(4097)
                if len(data) <= 4096:
                    error = strict_json(data)
                    if (
                        isinstance(error, dict)
                        and isinstance(error.get("error"), str)
                        and error["error"] in SAFE_ERRORS
                    ):
                        code = error["error"]
            except (OSError, ValueError):
                pass
            finally:
                exc.close()
            raise PrivacyError(code, stage="transport") from None
        except (OSError, ValueError, urllib.error.URLError):
            raise PrivacyError("http_request_failed", stage="transport") from None

    def link(self, session_id):
        valid_id(session_id)
        row = self.store.db.execute(
            "SELECT * FROM chat_links WHERE scope=? AND server=? AND session_id=?",
            (self.scope, self.server, session_id),
        ).fetchone()
        if not row:
            raise PrivacyError("unknown_local_conversation")
        return dict(row)

    @staticmethod
    def metadata(row):
        return {
            "session_id": row["session_id"],
            "status": row["status"],
            "revision": row["revision"],
        }

    def create(self, request_id):
        valid_id(request_id)
        prior = self.store.db.execute(
            "SELECT * FROM chat_links WHERE scope=? AND server=? AND creation_id=?",
            (self.scope, self.server, request_id),
        ).fetchone()
        if prior:
            return self.metadata(prior)
        response = self.request(
            "POST",
            "/v1/conversations",
            {"request_id": request_id, "registry_id": self.registry_id},
        )
        fields(response, {"session_id", "status", "revision"})
        valid_id(response["session_id"])
        if (
            response["status"] != "active"
            or type(response["revision"]) is not int
            or response["revision"] != 0
        ):
            raise PrivacyError("invalid_conversation_response")
        with self.store.transaction():
            self.store.db.execute(
                "INSERT OR IGNORE INTO chat_links VALUES (?,?,?,?,0,'active','{}',NULL,NULL)",
                (self.scope, self.server, response["session_id"], request_id),
            )
        return self.metadata(self.link(response["session_id"]))

    def check_bindings(self, bindings):
        for token, binding in bindings.items():
            entity = self.store.entity(self.scope, token=token)
            if not entity or entity["entity_id"] != binding["entity_id"]:
                raise PrivacyError("local_registry_changed", stage="restoration")

    def send(
        self, session_id, request_id, *, regenerate_after_attempt=None, use_memory=True
    ):
        valid_id(request_id)
        payload = self.engine.payload(request_id)
        with self.store.transaction():
            link = self.link(session_id)
            args = (self.scope, self.server, session_id, request_id)
            outbox = self.store.db.execute(
                "SELECT * FROM chat_outbox WHERE scope=? AND server=? AND session_id=? AND request_id=?",
                args,
            ).fetchone()
            if outbox:
                body, bindings = (
                    json.loads(outbox["body"]),
                    json.loads(outbox["bindings"]),
                )
                if body["message"] != payload:
                    raise PrivacyError("request_id_conflict")
                if body.get("use_memory", True) != use_memory:
                    raise PrivacyError("request_id_conflict")
                cached = json.loads(outbox["response"]) if outbox["response"] else None
            else:
                if link["status"] != "active":
                    raise PrivacyError("conversation_closed")
                if link["close_body"] is not None:
                    raise PrivacyError("local_close_pending")
                pending = self.store.db.execute(
                    "SELECT request_id FROM chat_outbox WHERE scope=? AND server=? AND session_id=? AND response IS NULL",
                    args[:3],
                ).fetchone()
                if pending:
                    raise PrivacyError("local_turn_pending")
                bindings = json.loads(link["bindings"])
                self.check_bindings(bindings)
                for ref in payload["entity_refs"]:
                    entity = self.store.entity(self.scope, token=ref["token"])
                    if not entity or entity["type"] != ref["type"]:
                        raise PrivacyError(
                            "response_token_not_registered", stage="restoration"
                        )
                    bindings[ref["token"]] = {
                        k: entity[k] for k in ("entity_id", "canonical", "label")
                    }
                body = {"expected_revision": link["revision"], "message": payload}
                # 서버에는 토큰 목록만 보낸다. 이름/별칭/복원 대응표는 bindings에만 남긴다.
                for entity in self.store.list_entities(self.scope)[:1000]:
                    if entity["status"] == "confirmed":
                        bindings[entity["token"]] = {
                            k: entity[k] for k in ("entity_id", "canonical", "label")
                        }
                # 자동 마스킹으로 발급된 provisional 토큰도 이미 이 서버에 전송한
                # 동일 entity_id라면 기억 복원에 사용할 수 있다. 이름은 전송하지 않는다.
                for row in self.store.db.execute(
                    "SELECT bindings FROM chat_links WHERE scope=? AND server=?",
                    (self.scope, self.server),
                ):
                    for token, prior in json.loads(row[0]).items():
                        entity = self.store.entity(self.scope, token=token)
                        if entity and entity["entity_id"] == prior["entity_id"]:
                            bindings[token] = {
                                k: entity[k]
                                for k in ("entity_id", "canonical", "label")
                            }
                body["memory_entity_refs"] = refs_for(" ".join(sorted(bindings)[:1000]))
                body["use_memory"] = use_memory
                self.store.db.execute(
                    "INSERT INTO chat_outbox VALUES (?,?,?,?,?,?,NULL)",
                    (*args, canonical_json(body), canonical_json(bindings)),
                )
                cached = None
        self.check_bindings(bindings)
        # 비용 동의는 outbox에 저장하지 않아 평범한 재전송에 자동 재사용되지 않는다.
        wire_body = dict(body)
        if regenerate_after_attempt is not None:
            wire_body["regenerate_after_attempt"] = regenerate_after_attempt
        if cached is not None:
            # 다른 클라이언트의 기억 수정·제외를 로컬 캐시가 우회하지 못하게 한다.
            self.show(session_id)
        response = cached or self.request(
            "POST", f"/v1/conversations/{session_id}/turns", wire_body
        )
        restored = self.restore_response(
            session_id, request_id, body, bindings, response
        )
        with self.store.transaction():
            existing = self.store.db.execute(
                "SELECT response FROM chat_outbox WHERE scope=? AND server=? AND session_id=? AND request_id=?",
                args,
            ).fetchone()
            if existing[0] is not None:
                if json.loads(existing[0]) != response:
                    raise PrivacyError("conversation_response_conflict")
            else:
                current = self.link(session_id)
                if (
                    current["revision"] != body["expected_revision"]
                    or current["status"] != "active"
                ):
                    raise PrivacyError("stale_local_conversation")
                self.store.db.execute(
                    "UPDATE chat_outbox SET response=? WHERE scope=? AND server=? AND session_id=? AND request_id=?",
                    (canonical_json(response), *args),
                )
                self.store.db.execute(
                    "UPDATE chat_links SET revision=?,bindings=?,close_body=NULL WHERE scope=? AND server=? AND session_id=?",
                    (response["revision"], canonical_json(bindings), *args[:3]),
                )
        return restored

    def restore_response(self, session_id, request_id, body, bindings, response):
        expected = {
            "session_id",
            "request_id",
            "revision",
            "masked_reply",
            "action",
            "allowed_entity_refs",
            "response_source",
        }
        if "memory_entity_refs" in body:
            expected.add("memory")
        fields(
            response,
            expected,
        )
        revision(response["revision"])
        if (
            response["session_id"] != session_id
            or response["request_id"] != request_id
            or response["revision"] != body["expected_revision"] + 1
            or response["response_source"] != "model"
        ):
            raise PrivacyError("invalid_conversation_response", stage="restoration")
        if not isinstance(response["action"], str) or response["action"] not in ACTIONS:
            raise PrivacyError("invalid_conversation_action", stage="restoration")
        allowed_refs = response["allowed_entity_refs"]
        if not isinstance(allowed_refs, list) or any(
            not isinstance(r, dict)
            or set(r) != {"type", "token"}
            or not isinstance(r["token"], str)
            for r in allowed_refs
        ):
            raise PrivacyError("invalid_conversation_refs", stage="restoration")
        allowed = {r["token"] for r in allowed_refs}
        if allowed_refs != refs_for(" ".join(sorted(allowed))) or not allowed <= set(
            bindings
        ):
            raise PrivacyError("invalid_conversation_refs", stage="restoration")
        if "memory_entity_refs" not in body and allowed != set(bindings):
            raise PrivacyError("invalid_conversation_refs", stage="restoration")
        if "memory" in response:
            memory = fields(response["memory"], {"status", "sources"})
            if (
                not isinstance(memory["status"], str)
                or memory["status"]
                not in {
                    "disabled",
                    "empty",
                    "no_registry",
                    "paused",
                    "provided",
                    "unavailable",
                }
                or not isinstance(memory["sources"], list)
                or len(memory["sources"]) > 3
            ):
                raise PrivacyError("invalid_conversation_response", stage="restoration")
            for source in memory["sources"]:
                fields(source, {"source_id", "session_id", "request_id", "recorded_at"})
                for key in ("source_id", "session_id", "request_id"):
                    valid_id(source[key])
                if not isinstance(source["recorded_at"], str):
                    raise PrivacyError(
                        "invalid_conversation_response", stage="restoration"
                    )
        self.check_bindings(bindings)
        validate_generated(response["masked_reply"], allowed)
        text = TOKEN.sub(
            lambda match: bindings[match.group()]["canonical"], response["masked_reply"]
        )
        return {**response, "restored_text": text, "grammar_correction": "not_applied"}

    def show(self, session_id):
        self.link(session_id)
        return self.request("GET", f"/v1/conversations/{session_id}")

    def exclude_memory(self, session_id):
        self.link(session_id)
        return self.request("DELETE", f"/v1/conversations/{session_id}/memory")

    def amend_memory(
        self,
        session_id,
        source_request_id,
        request_id,
        expected_memory_revision=0,
        *,
        delete=False,
    ):
        self.link(session_id)
        body = {
            "request_id": request_id,
            "source_request_id": source_request_id,
            "expected_memory_revision": expected_memory_revision,
        }
        if delete:
            body["delete"] = True
        else:
            body["message"] = self.engine.payload(request_id)
        return self.request(
            "POST", f"/v1/conversations/{session_id}/memory/amendments", body
        )

    def close(self, session_id, request_id=None):
        with self.store.transaction():
            link = self.link(session_id)
            if link["close_body"]:
                body = json.loads(link["close_body"])
                if request_id is not None and request_id != body["request_id"]:
                    raise PrivacyError("request_id_conflict")
                cached = (
                    json.loads(link["close_response"])
                    if link["close_response"]
                    else None
                )
            else:
                request_id = request_id or "close_" + uuid.uuid4().hex
                valid_id(request_id)
                body = {"request_id": request_id, "expected_revision": link["revision"]}
                self.store.db.execute(
                    "UPDATE chat_links SET close_body=? WHERE scope=? AND server=? AND session_id=?",
                    (canonical_json(body), self.scope, self.server, session_id),
                )
                cached = None
        response = cached or self.request(
            "POST", f"/v1/conversations/{session_id}/close", body
        )
        fields(response, {"session_id", "request_id", "status", "revision"})
        if (
            response["session_id"] != session_id
            or response["request_id"] != body["request_id"]
            or response["status"] != "closed"
            or type(response["revision"]) is not int
            or response["revision"] != body["expected_revision"]
        ):
            raise PrivacyError("invalid_conversation_response")
        with self.store.transaction():
            self.store.db.execute(
                "UPDATE chat_links SET status='closed',close_response=? WHERE scope=? AND server=? AND session_id=?",
                (canonical_json(response), self.scope, self.server, session_id),
            )
        return response
