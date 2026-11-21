"""장기 문맥에서 최근 대화와 사용자 근거·정정을 보존하는지 확인한다."""

import unittest
from dataclasses import replace

from conversation.config import ConversationSettings
from conversation.history import prepare_history
from privmask.protocol import PrivacyError


class HistoryTest(unittest.TestCase):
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
