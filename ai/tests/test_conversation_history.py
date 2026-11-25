"""장기 문맥에서 최근 대화와 사용자 근거·정정을 보존하는지 확인한다."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from conversation.config import ConversationSettings
from conversation.history import NOTE_POLICY, prepare_history
from conversation.prompts import messages_for
from conversation.responder import ConversationResponder
from privmask.protocol import PrivacyError


class HistoryTest(unittest.TestCase):
    def test_compaction_never_presents_cancelled_schedule_alone(self):
        plan = "발표는 금요일에 하기로 했어."
        cancel = "방금 말한 일정은 취소했어."
        words = [
            f"발표 자료 {i}번을 검토했어. " + "발표 자료를 준비했어. " * 12
            for i in range(1, 40)
        ]
        words += [plan, cancel] + ["산책하면서 주변 풍경을 바라봤어. " * 50] * 20
        turns = [
            {
                "request_id": str(i),
                "turn_index": i,
                "payload": {"masked_text": w},
                "reply": "알겠습니다.",
            }
            for i, w in enumerate(words, 1)
        ]
        for budget, expected in [(6000, True), (85, False)]:
            with self.subTest(budget=budget):
                messages, notes = prepare_history(
                    turns,
                    "예전 발표는 언제였지?",
                    set(),
                    None,
                    "",
                    ConversationSettings(context_note_chars=budget),
                )
                self.assertEqual(plan in notes, expected)
                self.assertEqual(cancel in notes, expected)
                self.assertEqual(messages[-1]["content"], "예전 발표는 언제였지?")

        settings = ConversationSettings(
            provider="bedrock",
            server_token="synthetic-service-token",
            bedrock_region="ap-southeast-2",
            bedrock_prompt_arn="arn:aws:bedrock:ap-southeast-2:123456789012:prompt/TESTPROMPT:2",
        )
        with patch("boto3.session.Session") as session:
            client = session.return_value.client.return_value
            client.converse.return_value = {
                "stopReason": "end_turn",
                "output": {
                    "message": {
                        "role": "assistant",
                        "content": [
                            {
                                "text": '{"reply":"그 일정은 취소됐어요.","action":"respond"}'
                            }
                        ],
                    }
                },
            }
            ConversationResponder(settings).respond(
                turns, "예전 발표는 언제였지?", set()
            )
        client.converse.assert_called_once()
        body = client.converse.call_args.kwargs
        guidance = body["promptVariables"]["response_guidance"]["text"]
        self.assertLess(guidance.index(plan), guidance.index(cancel))
        self.assertEqual(
            body["messages"][-1]["content"][0]["text"], "예전 발표는 언제였지?"
        )

    def test_recent_pairs_leave_room_for_the_archived_preference(self):
        turns = [
            {
                "request_id": f"turn-{i}",
                "turn_index": i,
                "payload": {"masked_text": "오늘 들은 소리."},
                "reply": "전에 들은 소리 같아요. " * 12,
                "action": "respond" if i < 3 else "ask_followup",
            }
            for i in range(1, 10)
        ]
        change = "이제는 궁금한 걸 하나씩 물어봐 줘."
        turns[2]["payload"]["masked_text"] = change
        current = "바람이 불었어."
        recent = messages_for(turns[-2:], current, set())
        limit = (
            sum(len(m["content"]) for m in recent)
            + len("\n" + NOTE_POLICY + "[]")
            + 500
        )
        messages, notes = prepare_history(
            turns,
            current,
            set(),
            None,
            "",
            ConversationSettings(context_recent_turns=2, max_prompt_chars=limit),
        )
        self.assertIn(change, notes)
        self.assertEqual(messages[-2]["content"], turns[-1]["reply"])
        self.assertLessEqual(
            sum(len(m["content"]) for m in messages) + len(notes) + 500, limit
        )

    def test_archived_change_survives_a_topic_switch(self):
        change = "앞으로는 얘기할 때마다 한 가지씩 물어봐 줘."
        turns = [
            {
                "request_id": f"r-{i}",
                "turn_index": i,
                "payload": {"masked_text": "아직 생각 중이야."},
                "reply": "이전 답변. " * 40,
                "action": "respond" if i < 8 else "ask_followup",
            }
            for i in range(1, 25)
        ]
        turns[7]["payload"]["masked_text"] = change
        messages, notes = prepare_history(
            turns,
            "파란 조각을 집었어.",
            set(),
            None,
            "",
            ConversationSettings(
                max_prompt_chars=3800, context_recent_turns=2, context_note_chars=100
            ),
        )
        self.assertNotIn(change, [message["content"] for message in messages])
        self.assertIn(change, notes)
        self.assertNotIn("이전 답변", notes)

    def test_compaction_retains_opening_and_later_change_in_their_own_words(self):
        opening = "오늘은 내가 말을 꺼낼 때까지 내 이야기를 가만히 받아줘."
        override = "지금부터는 궁금한 걸 물어봐도 돼."
        turns = [
            {
                "turn_index": i,
                "request_id": f"r-{i}",
                "payload": {"masked_text": opening if i == 1 else "산책을 했어."},
                "reply": "예전 AI가 추측한 내용. " * 60,
            }
            for i in range(1, 25)
        ]
        turns[-1]["payload"]["masked_text"] = override
        settings = ConversationSettings(
            max_prompt_chars=5000, context_recent_turns=2, context_note_chars=230
        )
        messages, notes = prepare_history(
            turns, "이제 다른 이야기인데, 책을 빌렸어.", set(), None, "", settings
        )
        self.assertIn(opening, notes)
        self.assertNotIn("예전 AI", notes)
        self.assertIn(override, [message["content"] for message in messages])
        self.assertEqual(messages[-1]["content"], "이제 다른 이야기인데, 책을 빌렸어.")

    def test_60_turns_fit_with_original_correction_and_without_ai_inference(self):
        turns = [
            {
                "request_id": f"turn-{i}",
                "turn_index": i,
                "payload": {"masked_text": "산책 중 주변 소리를 들었다. " * 40},
                "reply": "확인되지 않은 AI의 추측이다. " * 10,
            }
            for i in range(1, 61)
        ]
        correction = "정정할게. [PERSON_001]과 발표한 시간은 7분이고 질문은 3개야. 일요일 약속은 취소했어."
        turns[2]["payload"]["masked_text"] = correction
        settings = ConversationSettings(max_prompt_chars=16000)
        messages, guidance = prepare_history(
            turns,
            "발표 시간과 취소된 약속을 확인해줘.",
            {"[PERSON_001]"},
            [],
            "현재 사용자 선호",
            settings,
        )
        self.assertIn(correction, guidance)
        self.assertNotIn("확인되지 않은 AI의 추측", guidance)
        self.assertEqual(messages[-1]["content"], "발표 시간과 취소된 약속을 확인해줘.")
        self.assertLessEqual(
            sum(len(m["content"]) for m in messages) + len(guidance) + 500, 16000
        )
        self.assertEqual(len(messages), 14)

    def test_compaction_can_be_disabled_for_full_history_comparison(self):
        turns = [
            {
                "request_id": "old",
                "turn_index": 1,
                "payload": {"masked_text": "긴 사용자 입력 " * 1000},
                "reply": "응답",
            }
        ]
        with self.assertRaisesRegex(PrivacyError, "context_limit_reached"):
            prepare_history(
                turns,
                "다음 이야기",
                set(),
                [],
                "지침",
                replace(
                    ConversationSettings(),
                    max_prompt_chars=5000,
                    context_compaction_enabled=False,
                ),
            )

    def test_current_input_is_never_silently_truncated(self):
        with self.assertRaisesRegex(PrivacyError, "context_limit_reached"):
            prepare_history(
                [],
                "현재 발언 " * 1000,
                set(),
                [],
                "지침",
                ConversationSettings(max_prompt_chars=2000),
            )
