"""관리형 프롬프트의 요청 형식·이력 순서·재요청 지침을 검증한다."""

import json
import os
import unittest
from unittest.mock import Mock, patch

import boto3
from botocore.stub import Stubber

from conversation.bedrock import OUTPUT_SCHEMA, converse
from conversation.config import ConversationSettings
from conversation.prompts import (
    GROUNDING_POLICY,
    MEMORY_POLICY,
    STYLES,
    managed_policy_digest,
    messages_for,
    policy_for,
)
from conversation.responder import ConversationResponder
from privmask.protocol import PrivacyError, canonical_json

ARN = "arn:aws:bedrock:ap-southeast-2:123456789012:prompt/TESTPROMPT:2"


class ManagedPromptTest(unittest.TestCase):
    def settings(self, **overrides):
        values = {
            "provider": "bedrock",
            "server_token": "synthetic-service-token",
            "bedrock_region": "ap-southeast-2",
            "bedrock_prompt_arn": ARN,
            "bedrock_output_mode": "json_schema",
        }
        return ConversationSettings(**(values | overrides))

    def invoke_stubbed(self, settings, messages, expected, **kwargs):
        client = boto3.Session(
            aws_access_key_id="synthetic",
            aws_secret_access_key="synthetic",
            region_name="ap-southeast-2",
        ).client("bedrock-runtime")
        response = {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {"text": '{"reply":"수고하셨어요.","action":"respond"}'}
                    ],
                }
            },
            "stopReason": "end_turn",
            "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
            "metrics": {"latencyMs": 1},
        }
        with Stubber(client) as stubber:
            stubber.add_response("converse", response, expected)
            session = Mock()
            session.client.return_value = client
            with patch("boto3.session.Session", return_value=session):
                result = converse(settings, messages, **kwargs)
            stubber.assert_no_pending_responses()
        self.assertIn("수고하셨어요", result)

    def schema(self):
        return {
            "textFormat": {
                "type": "json_schema",
                "structure": {
                    "jsonSchema": {
                        "name": "diary_conversation",
                        "schema": json.dumps(OUTPUT_SCHEMA, separators=(",", ":")),
                    }
                },
            }
        }

    def test_first_turn_uses_only_arn_and_variables(self):
        self.invoke_stubbed(
            self.settings(),
            [
                {"role": "system", "content": "전송되면 안 되는 로컬 지침"},
                {"role": "user", "content": "첫 발화"},
            ],
            {
                "modelId": ARN,
                "messages": [],
                "promptVariables": {
                    "first_user_message": {"text": "첫 발화"},
                    "allowed_tokens": {"text": "[]"},
                    "response_guidance": {"text": "기본 대화 정책을 따르세요."},
                },
                "outputConfig": self.schema(),
            },
        )

    def test_history_is_appended_without_duplicating_first_user(self):
        self.invoke_stubbed(
            self.settings(),
            [
                {"role": "system", "content": "로컬 지침"},
                {"role": "user", "content": "첫 발화"},
                {"role": "assistant", "content": "이전 답변"},
                {"role": "user", "content": "새 발화"},
            ],
            {
                "modelId": ARN,
                "messages": [
                    {"role": "assistant", "content": [{"text": "이전 답변"}]},
                    {"role": "user", "content": [{"text": "새 발화"}]},
                ],
                "promptVariables": {
                    "first_user_message": {"text": "첫 발화"},
                    "allowed_tokens": {"text": '["[PERSON_001]","[PERSON_002]"]'},
                    "response_guidance": {"text": "형식을 지켜 다시 답하세요."},
                },
                "outputConfig": self.schema(),
            },
            allowed={"[PERSON_002]", "[PERSON_001]"},
            response_guidance="형식을 지켜 다시 답하세요.",
        )

    def test_direct_model_mode_still_supplies_system_and_token_limit(self):
        self.invoke_stubbed(
            self.settings(bedrock_prompt_arn="", model_name="explicit-model"),
            [
                {"role": "system", "content": "로컬 지침"},
                {"role": "user", "content": "첫 발화"},
            ],
            {
                "modelId": "explicit-model",
                "messages": [{"role": "user", "content": [{"text": "첫 발화"}]}],
                "system": [{"text": "로컬 지침"}],
                "inferenceConfig": {"maxTokens": 1024},
                "outputConfig": self.schema(),
            },
        )

    def test_direct_model_caches_only_the_selected_style_policy(self):
        model = "au.anthropic.claude-sonnet-4-6"
        allowed_token = "[PERSON_001]"
        for style in STYLES:
            with self.subTest(style=style):
                messages = messages_for([], "첫 발화", {allowed_token}, [], style)
                system = messages[0]["content"]
                policy = policy_for(style)
                suffix = system.removeprefix(policy)
                self.assertIn(allowed_token, suffix)
                self.assertIn("과거 기록 데이터", suffix)
                self.invoke_stubbed(
                    self.settings(bedrock_prompt_arn="", model_name=model),
                    messages,
                    {
                        "modelId": model,
                        "messages": [
                            {"role": "user", "content": [{"text": "첫 발화"}]}
                        ],
                        "system": [
                            {"text": policy},
                            {"cachePoint": {"type": "default"}},
                            {"text": suffix},
                        ],
                        "inferenceConfig": {"maxTokens": 1024},
                        "outputConfig": self.schema(),
                    },
                    conversation_style=style,
                )

    def test_unversioned_draft_and_cross_region_prompt_are_rejected(self):
        invalid = [
            ARN.rsplit(":", 1)[0],
            ARN.rsplit(":", 1)[0] + ":DRAFT",
            ARN.replace("ap-southeast-2", "us-east-1"),
        ]
        for arn in invalid:
            with self.subTest(arn=arn), self.assertRaises(PrivacyError):
                self.settings(bedrock_prompt_arn=arn).validate_service()

    def test_environment_supports_managed_prompt_without_direct_model_name(self):
        with patch.dict(
            os.environ,
            {
                "CONVERSATION_PROVIDER": "bedrock",
                "CONVERSATION_SERVER_TOKEN": "synthetic-service-token",
                "CONVERSATION_BEDROCK_REGION": "ap-southeast-2",
                "CONVERSATION_BEDROCK_PROMPT_ARN": ARN,
            },
            clear=True,
        ):
            settings = ConversationSettings.from_environment()
            settings.validate_service()
            self.assertEqual(settings.model_identifier, ARN)
            self.assertEqual(settings.model_name, "")

    def test_only_matching_version_and_style_omit_redundant_policies(self):
        self.assert_policy_in_guidance("", expected=True)
        self.assert_policy_in_guidance(
            managed_policy_digest(ARN + "0", "guided"), expected=True
        )
        self.assert_policy_in_guidance(
            managed_policy_digest(ARN, "listening"), expected=True
        )
        self.assert_policy_in_guidance(
            managed_policy_digest(ARN, "guided"), expected=False
        )

    def assert_policy_in_guidance(self, digest, expected):
        settings = self.settings(bedrock_policy_digest=digest)
        with patch(
            "conversation.responder.converse",
            return_value='{"reply":"반가워요.","action":"respond"}',
        ) as invoke:
            ConversationResponder(settings).respond([], "안녕", set(), memories=[])
        guidance = invoke.call_args.kwargs["response_guidance"]
        self.assertIn("최대", guidance)
        self.assertEqual(GROUNDING_POLICY in guidance, expected)
        self.assertEqual(MEMORY_POLICY in guidance, expected)

    def test_output_repair_preserves_guidance_without_failed_response(self):
        with patch(
            "conversation.responder.converse",
            side_effect=[
                '{"reply":"무효 응답","action":"invalid"}',
                '{"reply":"수고하셨어요.","action":"respond"}',
            ],
        ) as invoke:
            result = ConversationResponder(self.settings()).respond(
                [], "오늘 이야기", set()
            )
        self.assertEqual(result["action"], "respond")
        self.assertEqual(invoke.call_count, 2)
        self.assertTrue(invoke.call_args.kwargs["response_guidance"])
        self.assertNotIn("무효 응답", str(invoke.call_args))

    def test_memory_is_passed_as_a_prompt_variable_without_changing_message_order(self):
        memories = [
            {
                "source_id": "source-1",
                "recorded_at": "2026-10-27T00:00:00+00:00",
                "masked_text": "[PERSON_001]과 발표를 연습했다.",
            }
        ]
        self.invoke_stubbed(
            self.settings(memory_enabled=True),
            [
                {"role": "system", "content": "로컬 지침"},
                {"role": "user", "content": "발표가 긴장돼."},
            ],
            {
                "modelId": ARN,
                "messages": [],
                "outputConfig": self.schema(),
                "promptVariables": {
                    "first_user_message": {"text": "발표가 긴장돼."},
                    "allowed_tokens": {"text": canonical_json(["[PERSON_001]"])},
                    "response_guidance": {"text": "기본 대화 정책을 따르세요."},
                    "memory_context": {"text": canonical_json(memories)},
                },
            },
            allowed={"[PERSON_001]"},
            memories=memories,
        )


if __name__ == "__main__":
    unittest.main()
