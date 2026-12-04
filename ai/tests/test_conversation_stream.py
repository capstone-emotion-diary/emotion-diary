import asyncio
import json
import threading
from unittest.mock import patch

from fastapi.testclient import TestClient

from conversation.config import ConversationSettings
from conversation.preview import ReplyPreview
from main import create_app
from privmask.protocol import POLICY_VERSION, SCHEMA_VERSION, TYPES


def test_preview_only_releases_safe_complete_text():
    for blocked in [
        "010 1234 5678예요",
        "a@example.net입니다",
        "[PERSON_999]",
        "[PERSON_X]",
    ]:
        seen = []
        preview = ReplyPreview(lambda _, data: seen.append(data["text"]), set(), 50)
        raw = json.dumps({"action": "respond", "reply": "들었어요. " + blocked})
        for char in raw:
            preview.feed(char)
        assert "".join(seen) == "들었어요."
    for limit, expected in [(8, "네"), (14, "네 [PERSON_001]")]:
        seen = []
        preview = ReplyPreview(
            lambda _, data: seen.append(data["text"]), {"[PERSON_001]"}, limit
        )
        for char in json.dumps({"reply": "네 [PERSON_001] 이야기군요."}):
            preview.feed(char)
        assert "".join(seen) == expected
        assert all("[PERSON_" not in delta or "[PERSON_001]" in delta for delta in seen)


def test_negotiated_limits_match_the_active_configuration(tmp_path):
    settings = ConversationSettings(
        database=str(tmp_path / "sessions.sqlite3"),
        server_token="synthetic-service-token",
        max_message_chars=1735,
    )
    app = create_app(conversation_settings=settings)
    with TestClient(app) as client:
        assert client.get("/v1/conversations/limits").status_code == 401
        result = client.get(
            "/v1/conversations/limits",
            headers={"Authorization": "Bearer " + settings.server_token},
        )
        assert result.status_code == 200
        assert result.json() == {
            "max_original_code_points": 2000,
            "max_masked_code_points": 1735,
        }
    assert ConversationSettings().max_message_chars == 3000


def setup_turn(tmp_path):
    settings = ConversationSettings(
        database=str(tmp_path / "chat.db"),
        server_token="synthetic-service-token",
        provider="bedrock",
        bedrock_region="ap-southeast-2",
        model_name="synthetic",
    )
    app = create_app(conversation_settings=settings)
    headers = {"Authorization": "Bearer " + settings.server_token}
    client = TestClient(app, headers=headers)
    session = client.post("/v1/conversations", json={"request_id": "create"}).json()[
        "session_id"
    ]
    path = f"/v1/conversations/{session}/turns"
    body = {
        "expected_revision": 0,
        "message": {
            "schema_version": SCHEMA_VERSION,
            "policy_version": POLICY_VERSION,
            "request_id": "turn",
            "masked_text": "오늘은 그냥 들어줘.",
            "entity_refs": [],
            "active_types": list(TYPES),
        },
    }
    return app, client, path, body, headers


def events(text):
    return [
        (lines[0][7:], json.loads(lines[1][6:]))
        for frame in text.strip().split("\n\n")
        if (lines := frame.splitlines())
    ]


def bedrock_events(chunks, stop=True):
    yield {"messageStart": {"role": "assistant"}}
    for text in chunks:
        yield {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": text}}}
    if stop:
        yield {"contentBlockStop": {"contentBlockIndex": 0}}
        yield {"messageStop": {"stopReason": "end_turn"}}


def test_first_delta_arrives_before_generation_can_finish_and_replay_is_cached(
    tmp_path,
):
    app, client, path, body, headers = setup_turn(tmp_path)
    received = threading.Event()

    def chunks():
        yield '{"reply":"잘 듣고'
        assert received.wait(5), "first HTTP body frame was buffered"
        yield ' 있어요.","action":"respond"}'

    # Exercise actual ASGI response frames. TestClient buffers them until EOF.
    async def run():
        async def receive():
            return {
                "type": "http.request",
                "body": json.dumps(body).encode(),
                "more_body": False,
            }

        output = []

        async def send(message):
            frame = message.get("body", b"").decode()
            if frame:
                output.extend(events(frame))
                if output[-1][0] == "delta":
                    received.set()

        await app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.4"},
                "method": "POST",
                "path": path + "/stream",
                "query_string": b"",
                "headers": [
                    (k.lower().encode(), v.encode()) for k, v in headers.items()
                ],
            },
            receive,
            send,
        )
        return output

    with patch("boto3.session.Session") as sdk:
        invoke = sdk.return_value.client.return_value.converse_stream
        invoke.return_value = {"stream": bedrock_events(chunks())}
        output = asyncio.run(run())
        assert [event for event, _ in output] == ["delta", "delta", "done"]
        done = output[-1][1]
        assert done["masked_reply"] == "".join(d["text"] for _, d in output[:-1])
        assert client.post(path, json=body).json() == done
        assert events(client.post(path + "/stream", json=body).text) == [("done", done)]
        assert invoke.call_count == 1


def test_repair_replaces_preview_and_failed_stream_is_not_retried(tmp_path):
    _, client, path, body, _ = setup_turn(tmp_path)
    with patch("boto3.session.Session") as sdk:
        invoke = sdk.return_value.client.return_value.converse_stream
        invoke.side_effect = [
            {"stream": bedrock_events(['{"reply":"안녕하세요.","action":"invalid"}'])},
            {"stream": bedrock_events(['{"reply":"듣고 있어요.'], stop=False)},
        ]
        result = events(client.post(path + "/stream", json=body).text)
        assert [e for e, _ in result] == ["delta", "reset", "delta", "error"]
        assert result[-1][1]["error"] == "bedrock_outcome_unknown"
        assert client.get(path.removesuffix("/turns")).json()["revision"] == 0
        assert (
            events(client.post(path + "/stream", json=body).text)[0][1]["error"]
            == "bedrock_outcome_unknown"
        )
        assert invoke.call_count == 2
