"""세션 API의 엄격한 요청·출력 계약."""

import json

from privacy_memory.memory import validate_generated
from privmask.protocol import PrivacyError, refs_for, valid_id, validate_payload

from .prompts import STYLES

ACTIONS = {"respond", "ask_followup", "offer_wrap_up"}


def fields(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise PrivacyError("invalid_conversation_fields", stage="request_validation")
    return value


def revision(value):
    if type(value) is not int or value < 0:
        raise PrivacyError("invalid_revision", stage="request_validation")
    return value


def identity_request(value):
    expected = {"request_id"}
    if isinstance(value, dict) and "registry_id" in value:
        expected.add("registry_id")
        valid_id(value["registry_id"])
    if isinstance(value, dict) and "style" in value:
        expected.add("style")
        conversation_style(value["style"])
    fields(value, expected)
    valid_id(value["request_id"])
    return value


def conversation_style(value):
    if not isinstance(value, str) or value not in STYLES:
        raise PrivacyError("invalid_conversation_style", stage="request_validation")


def style_request(value):
    fields(value, {"request_id", "expected_revision", "expected_style", "style"})
    valid_id(value["request_id"])
    revision(value["expected_revision"])
    conversation_style(value["expected_style"])
    conversation_style(value["style"])


def close_request(value):
    fields(value, {"request_id", "expected_revision"})
    valid_id(value["request_id"])
    revision(value["expected_revision"])
    return value


def turn_request(value, max_message_chars):
    expected = {"expected_revision", "message"}
    if isinstance(value, dict) and "use_memory" in value:
        expected.add("use_memory")
        if type(value["use_memory"]) is not bool:
            raise PrivacyError("invalid_conversation_fields")
    if isinstance(value, dict) and "memory_entity_refs" in value:
        expected.add("memory_entity_refs")
        refs = value["memory_entity_refs"]
        if (
            not isinstance(refs, list)
            or len(refs) > 1000
            or any(
                not isinstance(ref, dict)
                or set(ref) != {"type", "token"}
                or not isinstance(ref["token"], str)
                for ref in refs
            )
            or refs != refs_for(" ".join(ref["token"] for ref in refs))
        ):
            raise PrivacyError("invalid_entity_refs")
    if isinstance(value, dict) and "person_token_groups" in value:
        expected.add("person_token_groups")
        groups = value["person_token_groups"]
        permitted = {
            r["token"]
            for r in value.get("memory_entity_refs", [])
            if r["type"] == "PERSON"
        }
        if not isinstance(groups, list) or len(groups) > len(permitted) // 2:
            raise PrivacyError("invalid_person_token_groups")
        seen = set()
        for group in groups:
            if not isinstance(group, list) or not 2 <= len(group) <= len(permitted):
                raise PrivacyError("invalid_person_token_groups")
            for token in group:
                if (
                    not isinstance(token, str)
                    or token not in permitted
                    or token in seen
                ):
                    raise PrivacyError("invalid_person_token_groups")
                seen.add(token)
    if isinstance(value, dict) and "regenerate_after_attempt" in value:
        expected.add("regenerate_after_attempt")
        attempt = value["regenerate_after_attempt"]
        if type(attempt) is not int or attempt < 1:
            raise PrivacyError(
                "invalid_regeneration_attempt", stage="request_validation"
            )
    fields(value, expected)
    revision(value["expected_revision"])
    message = validate_payload(value["message"])
    if len(message["masked_text"]) > max_message_chars:
        raise PrivacyError("conversation_message_too_long", stage="request_validation")
    if not message["masked_text"].strip():
        raise PrivacyError("invalid_text", stage="request_validation")
    return value


def strict_json(text):
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError("duplicate_json_key")
            value[key] = item
        return value

    def constant(_):
        raise ValueError("invalid_json_constant")

    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)


def model_output(value, allowed, max_reply_chars):
    try:
        fields(value, {"reply", "action"})
    except PrivacyError:
        raise PrivacyError("invalid_model_response", stage="generation") from None
    reply = value["reply"]
    if not isinstance(reply, str) or not reply.strip() or len(reply) > max_reply_chars:
        raise PrivacyError("invalid_conversation_reply", stage="generation")
    if not isinstance(value["action"], str) or value["action"] not in ACTIONS:
        raise PrivacyError("invalid_conversation_action", stage="generation")
    validate_generated(reply, allowed)
    # 구조화 출력의 reply가 입력 JSON을 그대로 되풀이하는 경우를 구분한다.
    try:
        echoed = strict_json(reply)
    except (ValueError, TypeError):
        echoed = None
    if isinstance(echoed, (dict, list)):
        raise PrivacyError("conversation_json_echo", stage="generation")
    return {"reply": reply.strip(), "action": value["action"]}
