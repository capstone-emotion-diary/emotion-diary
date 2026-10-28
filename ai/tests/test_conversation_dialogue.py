"""선호의 누적·일시 예외와 종료 시 질문을 실제 응답 검증 경로로 확인한다."""

import json
import unittest
from unittest.mock import patch

from conversation.config import ConversationSettings
from conversation.dialogue import dialogue_state
from conversation.responder import ConversationResponder


def turn(text, reply="잘 들었어요."):
    return {"payload": {"masked_text": text}, "reply": reply}


class DialogueTest(unittest.TestCase):
    def test_uncertain_observation_is_not_changed_to_fact_and_other_fact_is_allowed(
        self,
    ):
        text = "[PERSON_003]이 손이 떨렸냐고 물었어. 내가 긴장한 걸 알아봤던 것 같아. 실제 질문은 교수님이 했어."
        with patch(
            "conversation.responder.converse",
            side_effect=[
                json.dumps(
                    {
                        "reply": "[PERSON_003]이 긴장한 모습을 알아봐 줬군요.",
                        "action": "respond",
                    }
                ),
                json.dumps(
                    {
                        "reply": "‘내가 긴장한 걸 알아봤던 것 같아’라고 표현하셨군요.",
                        "action": "respond",
                    }
                ),
            ],
        ) as invoke:
            value = self.responder().respond([], text, {"[PERSON_003]"})
        self.assertEqual(invoke.call_count, 2)
        self.assertIn("내가 긴장한 걸 알아봤던 것 같아", value["reply"])
        with patch(
            "conversation.responder.converse",
            return_value=json.dumps(
                {"reply": "실제 질문은 교수님이 하셨군요.", "action": "respond"}
            ),
        ):
            self.assertEqual(
                self.responder().respond([], text, {"[PERSON_003]"})["reply"],
                "실제 질문은 교수님이 하셨군요.",
            )

    def test_question_budget_and_explicit_request_override(self):
        turns = [
            turn("발표가 걱정돼.", "무엇이 걱정됐나요?"),
            turn("첫 질문이었어.", "어떤 느낌이었나요?"),
        ]
        self.assertFalse(dialogue_state(turns, "그냥 계속 들어줘.").can_ask)
        self.assertTrue(dialogue_state(turns, "나한테 질문해줘.").can_ask)
        self.assertFalse(
            dialogue_state(turns[:1], "앞으로 두 문장으로 답해줘.").can_ask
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

    def test_sentence_preference_survives_many_turns_and_repairs_once(self):
        turns = [turn("앞으로 두 문장 존댓말로 답해줘.")] + [
            turn("같은 이야기를 이어갈게.")
        ] * 14
        with patch(
            "conversation.responder.converse",
            side_effect=[
                json.dumps(
                    {"reply": "첫 문장이에요. 둘째예요. 셋째예요.", "action": "respond"}
                ),
                json.dumps({"reply": "첫 문장이에요. 둘째예요.", "action": "respond"}),
            ],
        ) as invoke:
            value = self.responder().respond(turns, "오늘 이야기를 정리해줘.", set())
        self.assertEqual(value["reply"], "첫 문장이에요. 둘째예요.")
        self.assertEqual(invoke.call_count, 2)
        self.assertIn(
            "최대 2문장", invoke.call_args_list[0].kwargs["response_guidance"]
        )

    def test_temporary_sentence_exception_does_not_change_later_preference(self):
        turns = [turn("두 문장으로 답해줘.")]
        self.assertEqual(
            dialogue_state(turns, "이번만 세 문장까지 괜찮아.").max_sentences, 3
        )
        turns.append(turn("이번만 세 문장까지 괜찮아."))
        self.assertEqual(dialogue_state(turns, "계속 들어줘.").max_sentences, 2)

    def test_wrapup_does_not_accept_question_and_normalizes_action(self):
        with patch(
            "conversation.responder.converse",
            side_effect=[
                json.dumps({"reply": "어떤 일이 있었나요?", "action": "respond"}),
                json.dumps(
                    {"reply": "오늘 이야기 잘 들었어요.", "action": "ask_followup"}
                ),
            ],
        ):
            value = self.responder().respond([], "오늘은 여기까지 할게.", set())
        self.assertEqual(value["action"], "offer_wrap_up")
        self.assertNotIn("?", value["reply"])

    def test_skipped_question_and_quoted_preference_are_not_new_instructions(self):
        state = dialogue_state(
            [turn("말하기 싫어.", "어떤 일이었나요?")],
            "메모에 '반말로 세 문장'이라고 써 있었어.",
        )
        self.assertEqual(state.speech, "존댓말")
        self.assertEqual(state.max_sentences, 4)
        self.assertEqual(state.answered_questions, ("어떤 일이었나요?",))

    def test_answered_question_is_rejected_instead_of_asked_again(self):
        turns = [
            turn("오늘 발표했어.", "어떤 순간에 긴장됐나요?"),
            turn("첫 질문을 받았을 때 긴장됐어."),
        ]
        with patch(
            "conversation.responder.converse",
            side_effect=[
                json.dumps(
                    {
                        "reply": "말해줘서 고마워요. 어떤 순간에 긴장됐나요?",
                        "action": "ask_followup",
                    }
                ),
                json.dumps({"reply": "첫 질문 때 긴장이 컸군요.", "action": "respond"}),
            ],
        ) as invoke:
            value = self.responder().respond(turns, "그 순간을 넘겨서 뿌듯해.", set())
        self.assertEqual(invoke.call_count, 2)
        self.assertNotIn("?", value["reply"])
