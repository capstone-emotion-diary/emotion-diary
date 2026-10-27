"""외부 호출 없이 Bedrock 연결 계약과 대화 저장의 실패 경계를 확인한다."""

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch

from conversation.api import failure
from conversation.config import ConversationSettings
from conversation.prompts import messages_for
from conversation.responder import ConversationResponder
from conversation.service import ConversationService
from conversation.store import ConversationStore
from privmask.protocol import PrivacyError, refs_for


class BedrockTests(unittest.TestCase):
    def setUp(self):
        self.settings = ConversationSettings(
            server_token="synthetic-token-for-tests",
            provider="bedrock",
            bedrock_region="ap-northeast-2",
            model_name="synthetic-model-id",
        )
        # SDK 응답 대역으로 요청/응답 계약만 검사한다. 실제 AWS 호출은 하지 않는다.
        self.client = MagicMock()
        self.boto = ModuleType("boto3")
        self.boto.session = MagicMock()
        self.factory_mock = self.boto.session.Session.return_value.client
        self.factory_mock.return_value = self.client
        config_module = ModuleType("botocore.config")
        config_module.Config = lambda **kwargs: kwargs
        errors = ModuleType("botocore.exceptions")
        errors.BotoCoreError = type("BotoCoreError", (Exception,), {})
        errors.NoCredentialsError = type(
            "NoCredentialsError", (errors.BotoCoreError,), {}
        )
        errors.ClientError = type("ClientError", (Exception,), {})
        self.client_error = errors.ClientError
        modules = patch.dict(
            sys.modules,
            {
                "boto3": self.boto,
                "botocore.config": config_module,
                "botocore.exceptions": errors,
            },
        )
        modules.start()
        self.addCleanup(modules.stop)
        self.queued = []

        def invoke(**kwargs):
            response, expected = self.queued.pop(0)
            self.assertEqual(kwargs, expected)
            if isinstance(response, Exception):
                raise response
            return response

        self.client.converse.side_effect = invoke

    def expected(self, messages):
        return {
            "modelId": self.settings.model_name,
            "system": [{"text": messages[0]["content"]}],
            "messages": [
                {"role": m["role"], "content": [{"text": m["content"]}]}
                for m in messages[1:]
            ],
            "inferenceConfig": {"maxTokens": 1024},
        }

    def queue(self, raw, messages, stop="end_turn"):
        self.queued.append(
            (
                {
                    "output": {
                        "message": {"role": "assistant", "content": [{"text": raw}]}
                    },
                    "stopReason": stop,
                    "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                    "metrics": {"latencyMs": 1},
                },
                self.expected(messages),
            )
        )

    def payload(self, request_id, text):
        return {
            "schema_version": "2.0",
            "policy_version": "pii-v4",
            "request_id": request_id,
            "masked_text": text,
            "entity_refs": refs_for(text),
            "active_types": ["PERSON", "ORGANIZATION", "PHONE", "EMAIL"],
        }

    def test_history_and_cached_turn(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ConversationStore(Path(directory) / "sessions.sqlite3")
            service = ConversationService(
                store, ConversationResponder(self.settings), self.settings
            )
            session_id = service.create("demo", {"request_id": "create_1"})[
                "session_id"
            ]
            text = "오늘 [PERSON_001]와 발표했어요."
            self.queue(
                '{"reply":"긴장하셨겠어요.","action":"respond"}',
                messages_for([], text, {"[PERSON_001]"}),
            )
            first = {"expected_revision": 0, "message": self.payload("turn_1", text)}
            result = service.turn("demo", session_id, first)
            self.assertEqual(result, service.turn("demo", session_id, first))
            _, turns = store.snapshot("demo", session_id)
            self.queue(
                '{"reply":"뿌듯함도 느끼셨군요.","action":"respond"}',
                messages_for(turns, "끝나니 뿌듯했어요.", {"[PERSON_001]"}),
            )
            service.turn(
                "demo",
                session_id,
                {
                    "expected_revision": 1,
                    "message": self.payload("turn_2", "끝나니 뿌듯했어요."),
                },
            )
            self.assertEqual(service.view("demo", session_id)["revision"], 2)
            self.assertEqual(self.queued, [])
            config = self.factory_mock.call_args.kwargs["config"]
            self.assertEqual(config["retries"]["total_max_attempts"], 1)

    def test_unknown_token_repaired_once(self):
        messages = messages_for([], "안녕", set())
        self.queue('{"reply":"[PERSON_999]님 안녕","action":"respond"}', messages)
        repaired = messages_for([], "안녕", set())
        repaired[0]["content"] += (
            "\n출력이 검증에 실패했습니다. 마지막 실제 사용자 메시지에 대해 허용 토큰과 reply/action JSON 형식을 지켜 짧게 다시 답하세요."
        )
        self.queue('{"reply":"안녕하세요.","action":"respond"}', repaired)
        result = ConversationResponder(self.settings).respond([], "안녕", set())
        self.assertEqual(result["reply"], "안녕하세요.")
        self.assertEqual(self.queued, [])

    def test_access_denied_does_not_store_turn(self):
        with tempfile.TemporaryDirectory() as directory:
            service = ConversationService(
                ConversationStore(Path(directory) / "s.db"),
                ConversationResponder(self.settings),
                self.settings,
            )
            session_id = service.create("demo", {"request_id": "create_1"})[
                "session_id"
            ]
            error = self.client_error("sensitive-provider-error")
            error.response = {"Error": {"Code": "AccessDeniedException"}}
            self.queued.append((error, self.expected(messages_for([], "안녕", set()))))
            with self.assertRaises(PrivacyError) as caught:
                service.turn(
                    "demo",
                    session_id,
                    {"expected_revision": 0, "message": self.payload("turn_1", "안녕")},
                )
            self.assertEqual(caught.exception.code, "bedrock_access_denied")
            self.assertEqual(failure(caught.exception).status_code, 502)
            self.assertNotIn("sensitive", str(caught.exception.details()))
            self.assertEqual(service.view("demo", session_id)["turns"], [])
            self.assertEqual(service.view("demo", session_id)["revision"], 0)

    def test_truncated_reply_rejected(self):
        self.queue(
            '{"reply":"안녕","action":"respond"}',
            messages_for([], "안녕", set()),
            "max_tokens",
        )
        with self.assertRaises(PrivacyError) as caught:
            ConversationResponder(self.settings).respond([], "안녕", set())
        self.assertEqual(caught.exception.code, "model_output_truncated")

    def test_missing_region_rejected_before_sdk(self):
        with self.assertRaises(PrivacyError) as caught:
            ConversationResponder(replace(self.settings, bedrock_region="")).respond(
                [], "안녕", set()
            )
        self.assertEqual(caught.exception.code, "conversation_model_not_configured")
        self.factory_mock.assert_not_called()

    def test_existing_chat_completions(self):
        settings = replace(
            self.settings,
            provider="chat_completions",
            model_base_url="https://example.com/v1",
            model_api_key="synthetic",
        )
        with patch(
            "conversation.responder.post_json",
            return_value={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": '{"reply":"안녕하세요.","action":"respond"}'
                        },
                    }
                ]
            },
        ) as post:
            self.assertEqual(
                ConversationResponder(settings).respond([], "안녕", set())["reply"],
                "안녕하세요.",
            )
        self.assertEqual(
            post.call_args.args[0], "https://example.com/v1/chat/completions"
        )
        self.factory_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
