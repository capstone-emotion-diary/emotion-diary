"""공통 전송 계약. 원문 대응표에 의존하지 않는다."""

import hashlib
import json
import re

from .contacts import rule_mentions

TYPES = ("PERSON", "ORGANIZATION", "PHONE", "EMAIL")
PREFIX = {"PERSON": "PERSON", "ORGANIZATION": "ORG", "PHONE": "PHONE", "EMAIL": "EMAIL"}
REVERSE_PREFIX = {v: k for k, v in PREFIX.items()}
SCHEMA_VERSION = "2.0"
POLICY_VERSION = "pii-v4"
ERROR_STAGES = {
    "detection",
    "alignment",
    "identity",
    "request_validation",
    "retrieval",
    "generation",
    "restoration",
    "transport",
}
REMOTE_ERRORS = {
    "memory_not_configured",
    "request_id_conflict",
    "unsupported_version",
    "invalid_request_fields",
    "invalid_entity_refs",
    "invalid_active_types",
    "invalid_text",
    "invalid_id",
    "unmasked_contact",
    "malformed_token",
    "generated_token_not_allowed",
    "generated_unmasked_contact",
    "invalid_generated_response",
    "model_output_truncated",
    "model_output_empty",
    "invalid_model_response",
    "http_request_failed",
    "invalid_embedding",
    "invalid_embedding_response",
    "embedding_contract_changed_use_new_database",
    "unauthorized",
    "service_unavailable",
    "internal_error",
    "invalid_json",
    "invalid_body_size",
}
TOKEN = re.compile(r"\[(PERSON|ORG|PHONE|EMAIL)_([0-9]{3,})\]")
MARKER = re.compile(r"\[(?:PERSON|ORG|PHONE|EMAIL)_", re.I)
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\Z")


class PrivacyError(Exception):
    """공개 오류에는 입력 원문 대신 정해진 오류 코드를 사용한다."""

    def __init__(self, code, *, stage=None, remote_code=None):
        self.code = code
        self.stage = stage if stage in ERROR_STAGES else None
        self.remote_code = remote_code if remote_code in REMOTE_ERRORS else None
        super().__init__(code)

    def details(self):
        result = {"error": self.code}
        if self.stage:
            result["stage"] = self.stage
        if self.remote_code:
            result["remote_error"] = self.remote_code
        return result


def canonical_json(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def fingerprint(value):
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def valid_id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise PrivacyError("invalid_id")
    return value


def tokens_in(text):
    if not isinstance(text, str):
        raise PrivacyError("invalid_text")
    matches = list(TOKEN.finditer(text))
    valid_starts = {m.start() for m in matches}
    if any(m.start() not in valid_starts for m in MARKER.finditer(text)):
        raise PrivacyError("malformed_token")
    return {m.group() for m in matches}


def refs_for(text):
    return [
        {"type": REVERSE_PREFIX[TOKEN.fullmatch(t).group(1)], "token": t}
        for t in sorted(tokens_in(text))
    ]


def validate_payload(payload, *, allow_unmasked_contacts=False):
    required = {
        "schema_version",
        "policy_version",
        "request_id",
        "masked_text",
        "entity_refs",
        "active_types",
    }
    if not isinstance(payload, dict) or set(payload) != required:
        raise PrivacyError("invalid_request_fields")
    if (
        payload["schema_version"] != SCHEMA_VERSION
        or payload["policy_version"] != POLICY_VERSION
    ):
        raise PrivacyError("unsupported_version")
    valid_id(payload["request_id"])
    text = payload["masked_text"]
    if not isinstance(text, str) or not text or len(text) > 20000:
        raise PrivacyError("invalid_text")
    if not allow_unmasked_contacts and rule_mentions(text, extended=True):
        raise PrivacyError("unmasked_contact", stage="request_validation")
    if payload["active_types"] != list(TYPES):
        raise PrivacyError("invalid_active_types")
    if payload["entity_refs"] != refs_for(text):
        raise PrivacyError("invalid_entity_refs")
    return payload
