"""로컬 전용 모드: 고정 응답을 돌려주는 가짜 모델 호출로 동작만 확인한다(합성 문장만 사용)."""

import io
import json
from contextlib import redirect_stdout
from unittest.mock import patch

import pytest

from conversation.prompts import POLICY
from local_only.__main__ import main
from local_only.config import LocalOnlySettings
from local_only.responder import LocalOnlyResponder
from local_only.session import LocalConversation, LocalSession
from privmask.protocol import PrivacyError

PATCH = "local_only.responder.post_json"


def reply(content, finish="stop", timings=True):
    result = {
        "choices": [{"finish_reason": finish, "message": {"content": content}}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 30},
    }
    if timings:
        result["timings"] = {
            "prompt_ms": 400.0,
            "predicted_ms": 1500.0,
            "predicted_per_second": 20.0,
        }
    return result


def output(text, action="respond"):
    return json.dumps({"reply": text, "action": action}, ensure_ascii=False)


def responder(**overrides):
    return LocalOnlyResponder(LocalOnlySettings(**overrides))


def test_rejects_non_loopback_model_server():
    for url in ("https://api.example.com/v1", "http://192.168.0.10:8082/v1"):
        with pytest.raises(PrivacyError) as error:
            responder(base_url=url)
        assert error.value.code == "detector_must_be_local"


def test_uses_external_mode_prompt_and_local_only_request():
    with patch(PATCH, return_value=reply(output("어떤 하루였어요?"))) as call:
        result = responder().respond([], "오늘 가상인물 한별이랑 산책했어.", set())
    assert result == {"reply": "어떤 하루였어요?", "action": "respond"}
    url, body, api_key = call.call_args.args
    assert url == "http://127.0.0.1:8082/v1/chat/completions"
    assert api_key is None
    assert call.call_args.kwargs["local_only"] is True
    # 외부 모드와 같은 대화 정책을 쓰고 원문이 그대로 들어간다.
    assert body["messages"][0]["content"].startswith(POLICY)
    assert body["messages"][-1] == {
        "role": "user",
        "content": "오늘 가상인물 한별이랑 산책했어.",
    }
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    schema = body["response_format"]["json_schema"]["schema"]
    assert body["response_format"]["type"] == "json_schema"
    assert schema["required"] == ["reply", "action"]
    assert set(schema["properties"]["action"]["enum"]) == {
        "respond",
        "ask_followup",
        "offer_wrap_up",
    }


def test_thinking_flag_can_be_turned_off():
    with patch(PATCH, return_value=reply(output("네."))) as call:
        responder(disable_thinking=False).respond([], "안녕", set())
    assert "chat_template_kwargs" not in call.call_args.args[1]


def test_output_schema_can_be_turned_off():
    with patch(PATCH, return_value=reply(output("네."))) as call:
        responder(output_schema=False).respond([], "안녕", set())
    assert call.call_args.args[1]["response_format"] == {"type": "json_object"}


def test_missing_action_field_is_rejected():
    # 스키마를 끈 상태에서 작은 모델이 action을 빠뜨리는 경우(Gemma에서 관찰)
    missing = json.dumps({"reply": "그랬군요."}, ensure_ascii=False)
    with patch(PATCH, side_effect=[reply(missing), reply(missing)]):
        with pytest.raises(PrivacyError) as error:
            responder(output_schema=False).respond([], "음", set())
    assert error.value.code == "invalid_model_response"


def test_raw_contact_in_reply_is_allowed_locally():
    # 외부 모드는 마스킹 안 된 연락처를 거절하지만, 로컬 모드는 원문을 다룬다(합성 번호).
    text = "010-0000-0000으로 연락하기로 하셨군요."
    with patch(PATCH, return_value=reply(output(text))):
        assert responder().respond([], "번호 받았어", set())["reply"] == text


def test_strips_leading_think_block():
    content = "<think>\n추론\n</think>\n" + output("좋았겠어요.")
    with patch(PATCH, return_value=reply(content)):
        assert responder().respond([], "맛있는 걸 먹었어", set())["reply"] == (
            "좋았겠어요."
        )


def test_retries_once_on_invalid_output_and_records_metrics():
    model = responder()
    with patch(
        PATCH, side_effect=[reply("JSON 아님"), reply(output("그랬군요."))]
    ) as call:
        assert model.respond([], "피곤했어", set())["reply"] == "그랬군요."
    assert call.call_count == 2
    assert (
        "출력 검증 실패(invalid_model_response)"
        in (call.call_args.args[1]["messages"][0]["content"])
    )
    assert [c["attempt"] for c in model.calls] == [0, 1]
    assert model.calls[1]["predicted_per_second"] == 20.0
    assert model.calls[1]["completion_tokens"] == 30


def test_gives_up_after_second_invalid_output():
    with patch(PATCH, side_effect=[reply("x"), reply(output("", "respond"))]):
        with pytest.raises(PrivacyError) as error:
            responder().respond([], "음", set())
    assert error.value.code == "invalid_conversation_reply"


def test_truncated_output_is_not_retried():
    with patch(PATCH, return_value=reply("{", finish="length")) as call:
        with pytest.raises(PrivacyError) as error:
            responder().respond([], "길게 말해줘", set())
    assert error.value.code == "model_output_truncated"
    assert call.call_count == 1


def test_conversation_turns_diary_and_saved_session(tmp_path):
    path = tmp_path / "session.json"
    conversation = LocalConversation(responder(), LocalSession(path))
    with patch(
        PATCH,
        side_effect=[
            reply(output("누구와 함께했어요?", "ask_followup")),
            reply(output("함께 걸어서 좋았겠어요.")),
            reply(output("가상인물 한별과 공원을 걸었다.")),
        ],
    ) as call:
        conversation.turn("공원에 다녀왔어.")
        conversation.turn("가상인물 한별이랑 같이 갔어.")
        diary, metrics = conversation.diary()
    assert diary == "가상인물 한별과 공원을 걸었다."
    assert metrics["calls"][0]["elapsed_ms"] >= 0
    # 두 번째 턴에는 첫 턴이 이력으로 들어간다.
    second = call.call_args_list[1].args[1]["messages"]
    assert second[1:] == [
        {"role": "user", "content": "공원에 다녀왔어."},
        {"role": "assistant", "content": "누구와 함께했어요?"},
        {"role": "user", "content": "가상인물 한별이랑 같이 갔어."},
    ]
    # 일기 재료는 사용자 발언만이다.
    diary_input = call.call_args_list[2].args[1]["messages"][1]["content"]
    assert json.loads(diary_input) == [
        "공원에 다녀왔어.",
        "가상인물 한별이랑 같이 갔어.",
    ]
    saved = LocalSession(path)
    assert [t["action"] for t in saved.turns] == ["ask_followup", "respond"]
    assert saved.data["model"] == "Qwen3-4B-Q4_K_M"
    assert saved.data["diary"]["text"] == diary
    with pytest.raises(PrivacyError) as error:
        LocalConversation(responder(), saved).turn("하나 더")
    assert error.value.code == "conversation_closed"


def test_rejects_empty_and_too_long_messages(tmp_path):
    conversation = LocalConversation(
        responder(max_message_chars=5), LocalSession(tmp_path / "s.json")
    )
    for text, code in (
        ("  ", "invalid_text"),
        ("여섯글자이상", "conversation_message_too_long"),
    ):
        with pytest.raises(PrivacyError) as error:
            conversation.turn(text)
        assert error.value.code == code
    assert not (tmp_path / "s.json").exists()


def test_stats_prints_metrics_without_conversation_text(tmp_path):
    path = tmp_path / "session.json"
    conversation = LocalConversation(responder(), LocalSession(path))
    with patch(PATCH, return_value=reply(output("고생했어요."))):
        conversation.turn("가상인물 한별 때문에 힘들었어.")
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        assert main(["stats", "--session", str(path)]) == 0
    printed = buffer.getvalue()
    assert "한별" not in printed and "고생" not in printed
    summary = json.loads(printed)
    assert summary["turns"] == 1
    assert summary["tokens_per_second_median"] == 20.0
