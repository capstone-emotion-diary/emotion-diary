"""대화 방식(guided·listening·comforting)별 시스템 지침을 검증한다."""

import hashlib
import json
import re
import unittest
from dataclasses import replace
from unittest.mock import patch

from conversation import prompts
from conversation.config import ConversationSettings
from conversation.prompts import (
    COMFORTING_POLICY,
    DEFAULT_STYLE,
    FLOW_COMMON,
    FLOW_POLICY,
    GROUNDING_POLICY,
    LISTENING_POLICY,
    POLICY,
    STYLES,
    flow_policy,
    messages_for,
    policy_for,
)
from conversation.responder import ConversationResponder
from privmask.protocol import PrivacyError

# 대화 방식 도입 직전(conversation-ko-v20-guided-recall-paper)의 POLICY 지문.
# guided 지침을 의도적으로 바꿀 때만 PROMPT_VERSION과 함께 갱신한다.
GUIDED_POLICY_SHA256 = (
    "ed6ca4e37c7ad4b22d60eb0489f5ec621b8e3b3802ffd2369fdce3636c89559e"
)

# 질문으로 이끄는 guided 전용 문장. 들어주기·다독이기 지침에 들어가면 서로 부딪힌다.
GUIDED_ONLY = (
    "매 턴 궁금한 것 하나를 직접 물어",
    "말을 시작하기 어렵거나 중간에 다음 이야기가 막히면 네가 질문으로 이끈다.",
    "질문 흐름 예시",
    "새 단서가 나오면 그 장면에서 본 것, 한 일, 그다음 일로 이어간다.",
)


class ConversationStyleTest(unittest.TestCase):
    def test_guided_policy_is_unchanged(self):
        self.assertEqual(DEFAULT_STYLE, "guided")
        self.assertEqual(policy_for("guided"), POLICY)
        self.assertEqual(policy_for(), POLICY)
        self.assertEqual(
            hashlib.sha256(POLICY.encode()).hexdigest(), GUIDED_POLICY_SHA256
        )

    def test_messages_default_to_guided(self):
        turns = [{"payload": {"masked_text": "산책했어."}, "reply": "좋았겠네요."}]
        allowed = {"[PERSON_001]"}
        self.assertEqual(
            messages_for(turns, "다음 얘기", allowed),
            messages_for(turns, "다음 얘기", allowed, style="guided"),
        )

    def test_common_rules_are_copied_verbatim(self):
        for line in FLOW_COMMON.splitlines():
            with self.subTest(line=line[:20]):
                self.assertIn(line, FLOW_POLICY)

    def test_new_styles_drop_guided_questioning(self):
        for style in ("listening", "comforting"):
            policy = policy_for(style)
            for phrase in GUIDED_ONLY:
                with self.subTest(style=style, phrase=phrase[:15]):
                    self.assertIn(phrase, POLICY)
                    self.assertNotIn(phrase, policy)
            self.assertIn(FLOW_COMMON, policy)
            self.assertTrue(policy.startswith(prompts.POLICY_HEADER + "\n"))
            self.assertTrue(policy.endswith("\n" + prompts.GROUNDING_POLICY))

    def test_each_style_sends_its_own_system_policy(self):
        systems = {
            style: messages_for([], "오늘 좀 지쳤어.", set(), style=style)[0]["content"]
            for style in STYLES
        }
        self.assertEqual(len(set(systems.values())), len(STYLES))
        self.assertIn(LISTENING_POLICY, systems["listening"])
        self.assertNotIn(COMFORTING_POLICY, systems["listening"])
        self.assertIn(COMFORTING_POLICY, systems["comforting"])
        self.assertNotIn(LISTENING_POLICY, systems["comforting"])

    def test_comforting_never_asks_first(self):
        self.assertIn("먼저 질문하지 않는다.", COMFORTING_POLICY)
        self.assertIn("action은 respond다", COMFORTING_POLICY)
        # 다독이기 예시의 AI 답은 물음표로 끝나지 않는다.
        replies = re.findall(r"→ AI “([^”]*)”", COMFORTING_POLICY)
        self.assertEqual(len(replies), 3)
        for reply in replies:
            self.assertFalse(reply.rstrip().endswith("?"), reply[:10])

    def test_policies_contain_no_masking_tokens(self):
        for style in STYLES:
            with self.subTest(style=style):
                self.assertIsNone(
                    re.search(r"\[[A-Z]+_\d{3}\]", flow_policy(style)),
                )

    def test_unknown_style_is_rejected(self):
        for value in ("", "Guided", "quick", None, 1, ["guided"]):
            with self.subTest(value=value):
                with self.assertRaises(PrivacyError) as caught:
                    policy_for(value)
                self.assertEqual(caught.exception.code, "invalid_conversation_style")
                with self.assertRaises(PrivacyError):
                    messages_for([], "안녕", set(), style=value)


ARN = "arn:aws:bedrock:ap-southeast-2:123456789012:prompt/GUIDEDPRMT:3"
LISTENING_ARN = "arn:aws:bedrock:ap-southeast-2:123456789012:prompt/LISTENPRMT:1"
COMFORTING_ARN = "arn:aws:bedrock:ap-southeast-2:123456789012:prompt/COMFORTPRM:1"
OUTPUT = {"reply": "네, 듣고 있어요.", "action": "respond"}


def settings(**overrides):
    values = {
        "provider": "bedrock",
        "server_token": "synthetic-service-token",
        "bedrock_region": "ap-southeast-2",
        "model_name": "synthetic-model",
    }
    return ConversationSettings(**(values | overrides))


def call(responder, **kwargs):
    with patch(
        "conversation.responder.converse", return_value=json.dumps(OUTPUT)
    ) as invoke:
        result = responder.respond([], "오늘 좀 지쳤어.", set(), **kwargs)
    return result, invoke


class ResponderStyleTest(unittest.TestCase):
    def test_direct_call_uses_style_policy_in_system_message(self):
        for style in STYLES:
            with self.subTest(style=style):
                result, invoke = call(ConversationResponder(settings()), style=style)
                self.assertEqual(result, OUTPUT)
                system = invoke.call_args.args[1][0]["content"]
                self.assertTrue(system.startswith(policy_for(style) + "\n"))

    def test_default_request_is_unchanged(self):
        _, default = call(ConversationResponder(settings()))
        _, guided = call(ConversationResponder(settings()), style="guided")

        def sent(invoke):
            # 남은 시간 제한(timeout_seconds)은 호출 시각마다 조금씩 달라 비교에서 뺀다.
            used, messages = invoke.call_args.args
            return (
                replace(used, timeout_seconds=0),
                messages,
                invoke.call_args.kwargs,
            )

        self.assertEqual(sent(default), sent(guided))
        self.assertTrue(
            default.call_args.args[1][0]["content"].startswith(POLICY + "\n")
        )

    def test_managed_prompt_uses_style_arn_and_guidance(self):
        managed = settings(
            model_name="",
            bedrock_prompt_arn=ARN,
            bedrock_prompt_arn_listening=LISTENING_ARN,
            bedrock_prompt_arn_comforting=COMFORTING_ARN,
        )
        expected = {
            "guided": ARN,
            "listening": LISTENING_ARN,
            "comforting": COMFORTING_ARN,
        }
        for style, arn in expected.items():
            with self.subTest(style=style):
                _, invoke = call(ConversationResponder(managed), style=style)
                self.assertEqual(invoke.call_args.args[0].bedrock_prompt_arn, arn)
                guidance = invoke.call_args.kwargs["response_guidance"]
                self.assertTrue(
                    guidance.startswith(
                        flow_policy(style) + "\n" + GROUNDING_POLICY + "\n"
                    )
                )

    def test_managed_prompt_without_style_arn_is_refused(self):
        responder = ConversationResponder(
            settings(model_name="", bedrock_prompt_arn=ARN)
        )
        for style in ("listening", "comforting"):
            with self.subTest(style=style):
                with patch("conversation.responder.converse") as invoke:
                    with self.assertRaises(PrivacyError) as caught:
                        responder.respond([], "안녕", set(), style=style)
                self.assertEqual(
                    caught.exception.code, "conversation_style_not_configured"
                )
                invoke.assert_not_called()

    def test_invalid_style_arn_is_a_configuration_error(self):
        broken = settings(
            model_name="",
            bedrock_prompt_arn=ARN,
            bedrock_prompt_arn_listening="arn:aws:bedrock:us-east-1:123456789012:prompt/LISTENPRMT:1",
        )
        with self.assertRaises(PrivacyError) as caught:
            broken.validate_service()
        self.assertEqual(caught.exception.code, "conversation_model_not_configured")

    def test_style_arns_load_from_environment(self):
        with patch.dict(
            "os.environ",
            {
                "CONVERSATION_BEDROCK_PROMPT_ARN_LISTENING": LISTENING_ARN,
                "CONVERSATION_BEDROCK_PROMPT_ARN_COMFORTING": COMFORTING_ARN,
            },
            clear=True,
        ):
            loaded = ConversationSettings.from_environment()
        self.assertEqual(loaded.bedrock_prompt_arn_listening, LISTENING_ARN)
        self.assertEqual(loaded.bedrock_prompt_arn_comforting, COMFORTING_ARN)

    def test_diary_generation_does_not_depend_on_style(self):
        diary = {"reply": "산책을 했다.", "action": "respond"}
        with patch(
            "conversation.responder.converse", return_value=json.dumps(diary)
        ) as invoke:
            text = ConversationResponder(settings()).compose_diary(
                [{"text": "산책했어."}]
            )
        self.assertEqual(text, "산책을 했다.")
        system = invoke.call_args.args[1][0]["content"]
        for style in ("listening", "comforting"):
            self.assertNotIn(flow_policy(style), system)


if __name__ == "__main__":
    unittest.main()
