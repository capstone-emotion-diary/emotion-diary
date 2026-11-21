"""Verify model-owned flow and server-enforced output boundaries."""

import json
import unittest
from unittest.mock import patch

from conversation.config import ConversationSettings
from conversation.context import active_people, retrieval_query
from conversation.dialogue import reply_char_limit
from conversation.responder import ConversationResponder
from privmask.protocol import PrivacyError


def turn(text, reply="잘 들었어요."):
    return {"payload": {"masked_text": text}, "reply": reply}


class DialogueTest(unittest.TestCase):
    def test_switch_resets_subject_and_short_ack_skips_history_search(self):
        history = [turn("[PERSON_001]과 약속 시간을 정했어.")]
        switch = "그 얘긴 됐고 오늘은 도자기 수업을 들었어."
        self.assertEqual(active_people(switch, history), set())
        self.assertEqual(
            active_people("컵이 갈라졌어.", history + [turn(switch)]), set()
        )
        self.assertNotIn("약속", retrieval_query(switch, history))
        self.assertIsNone(retrieval_query("응.", history))
        previous = turn("지난 발표 준비가 생각이 안 나.", "예전 기록을 찾아볼까요?")
        self.assertEqual(
            retrieval_query("응.", [previous]), previous["payload"]["masked_text"]
        )

    def responder(self):
        return ConversationResponder(
            ConversationSettings(
                server_token="synthetic-service-token",
                provider="bedrock",
                bedrock_region="ap-southeast-2",
                model_name="synthetic-model",
            )
        )

    def test_history_and_current_request_reach_model_without_flow_repair(self):
        history = [turn("오늘은 그냥 들어줘.", "어떤 순간이었나요?")]
        current = "이제 내가 쓸 질문 두 가지를 알려줘."
        output = {
            "reply": "‘언제 볼까?’ 또는 ‘내일 어때?’라고 해보세요.",
            "action": "respond",
        }
        with patch(
            "conversation.responder.converse", return_value=json.dumps(output)
        ) as invoke:
            self.assertEqual(self.responder().respond(history, current, set()), output)
        invoke.assert_called_once()
        self.assertEqual(
            invoke.call_args.args[1][1:],
            [
                {"role": "user", "content": history[0]["payload"]["masked_text"]},
                {"role": "assistant", "content": history[0]["reply"]},
                {"role": "user", "content": current},
            ],
        )

    def test_server_does_not_overwrite_model_action(self):
        for text, output in [
            ("이만 자러 갈게.", {"reply": "편히 쉬세요.", "action": "offer_wrap_up"}),
            (
                "오늘은 여기까지. 그때 뭐라고 물었지?",
                {"reply": "‘오늘 볼까?’였어요.", "action": "respond"},
            ),
            (
                "듣다가 궁금한 건 물어봐.",
                {"reply": "어떤 순간이었나요?", "action": "ask_followup"},
            ),
        ]:
            with (
                self.subTest(text=text),
                patch(
                    "conversation.responder.converse", return_value=json.dumps(output)
                ) as invoke,
            ):
                self.assertEqual(self.responder().respond([], text, set()), output)
                invoke.assert_called_once()

    def test_persistent_temporary_and_quoted_length_requests(self):
        history = [turn("앞으로 80자 이내로 답해줘.")]
        self.assertEqual(
            reply_char_limit(history, "이번만 20자 이하로 말해줘.", 100), 20
        )
        history.append(turn("이번만 20자 이하로 말해줘."))
        self.assertEqual(
            reply_char_limit(history, "‘10자 이내로 답해줘’라고 썼어.", 100), 80
        )
        self.assertEqual(reply_char_limit(history, "200자 이내로 답해줘.", 30), 30)

    def test_invalid_outputs_are_repaired_once_with_same_limits(self):
        for rejected, error in [
            ("🌱" * 11, "conversation_reply_length"),
            ("[PERSON_999]", "generated_token_not_allowed"),
            ("010-1234-5678", "generated_unmasked_contact"),
        ]:
            with (
                self.subTest(rejected=rejected),
                patch(
                    "conversation.responder.converse",
                    side_effect=[
                        json.dumps({"reply": rejected, "action": "respond"}),
                        json.dumps({"reply": "🌱" * 10, "action": "respond"}),
                    ],
                ) as invoke,
            ):
                result = self.responder().respond([], "10자 이내로 답해줘.", set())
                self.assertEqual(result["reply"], "🌱" * 10)
                self.assertEqual(invoke.call_count, 2)
                self.assertIn(error, invoke.call_args.kwargs["response_guidance"])
                self.assertIn("10자", invoke.call_args.kwargs["response_guidance"])

    def test_no_repair_call_after_generation_budget_exhausted(self):
        with (
            patch("conversation.responder.time.monotonic", side_effect=[0, 0, 61]),
            patch("conversation.responder.converse", return_value="{}") as invoke,
        ):
            with self.assertRaisesRegex(
                PrivacyError, "conversation_generation_timeout"
            ):
                self.responder().respond([], "그냥 들어줘.", set())
        invoke.assert_called_once()
