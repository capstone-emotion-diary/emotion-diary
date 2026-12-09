"""Server contact rejection remains independent from permissive local output."""

import pytest

from conversation.protocol import turn_request
from privmask.protocol import PrivacyError, validate_payload


def message(text):
    return {
        "schema_version": "2.0",
        "policy_version": "pii-v4",
        "request_id": "synthetic-output",
        "masked_text": text,
        "entity_refs": [],
        "active_types": ["PERSON", "ORGANIZATION", "PHONE", "EMAIL"],
    }


def test_conversation_accepts_names_without_contacts():
    text = "합성민수는 가상공방에 갔다."
    value = {"expected_revision": 0, "message": message(text)}
    assert turn_request(value, 20000)["message"]["masked_text"] == text


@pytest.mark.parametrize("text", ["010-0000-1234", "new@example.com"])
def test_conversation_rejects_unmasked_contacts(text):
    with pytest.raises(PrivacyError, match="unmasked_contact"):
        turn_request({"expected_revision": 0, "message": message(text)}, 20000)


@pytest.mark.parametrize("text", ["010-0000-1234", "new@example.com"])
def test_standalone_payload_still_rejects_contacts(text):
    with pytest.raises(PrivacyError, match="unmasked_contact"):
        validate_payload(message(text))


def test_other_conversation_contract_checks_remain():
    with pytest.raises(PrivacyError, match="invalid_text"):
        turn_request({"expected_revision": 0, "message": message("")}, 20000)
    with pytest.raises(PrivacyError, match="conversation_message_too_long"):
        turn_request({"expected_revision": 0, "message": message("x" * 11)}, 10)
