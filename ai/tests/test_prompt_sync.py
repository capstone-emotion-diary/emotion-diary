"""AWS 수정·발행의 중복 방지와 동시 편집 충돌을 검증한다."""

import copy
import io
import json
import unittest
from unittest.mock import Mock, patch

from conversation.prompts import POLICY, policy_for
from scripts.sync_bedrock_prompt import (
    definition_digest,
    main,
    prompt_definition,
    sync_prompt,
)

PROMPT_ID = "TESTPROMPT"
PROMPT_ARN = "arn:aws:bedrock:ap-southeast-2:123456789012:prompt/TESTPROMPT"
CONFIGURATION = {
    "modelId": "au.anthropic.claude-sonnet-4-6",
    "maxTokens": 1024,
    "variantName": "DiaryConversation",
}


class PromptSyncTest(unittest.TestCase):
    def setUp(self):
        self.definition = prompt_definition("diary-dev", CONFIGURATION)
        self.client = Mock()
        self.current = dict(self.definition, id=PROMPT_ID, arn=PROMPT_ARN)
        self.version = dict(self.current, version="1", arn=PROMPT_ARN + ":1")

    def test_unchanged_content_reuses_published_version(self):
        self.client.get_prompt.side_effect = [self.current, self.version]
        self.client.get_paginator.return_value.paginate.return_value = [
            {
                "promptSummaries": [
                    {
                        "version": "1",
                        "description": f"sha256:{definition_digest(self.definition)} git:local",
                    }
                ]
            }
        ]
        result, _, published = sync_prompt(
            self.client, self.definition, prompt_id=PROMPT_ID
        )
        self.assertFalse(published)
        self.assertEqual(result["arn"], PROMPT_ARN + ":1")
        self.client.update_prompt.assert_not_called()
        self.client.create_prompt_version.assert_not_called()

    def test_changed_content_preserves_encryption_and_publishes(self):
        old = copy.deepcopy(self.current)
        old["variants"][0]["inferenceConfiguration"]["text"]["maxTokens"] = 512
        old["customerEncryptionKeyArn"] = "existing-key-arn"
        self.client.get_prompt.side_effect = [old, self.current]
        self.client.get_paginator.return_value.paginate.return_value = [
            {"promptSummaries": []}
        ]
        self.client.create_prompt_version.return_value = self.version
        _, _, published = sync_prompt(self.client, self.definition, prompt_id=PROMPT_ID)
        self.assertTrue(published)
        self.assertEqual(
            self.client.update_prompt.call_args.kwargs["customerEncryptionKeyArn"],
            "existing-key-arn",
        )
        self.assertEqual(
            len(self.client.create_prompt_version.call_args.kwargs["clientToken"]), 64
        )

    def test_wrong_environment_prompt_is_not_modified(self):
        self.client.get_prompt.return_value = dict(self.current, name="diary-prod")
        with self.assertRaisesRegex(ValueError, "prompt_name_mismatch"):
            sync_prompt(self.client, self.definition, prompt_id=PROMPT_ID)
        self.client.update_prompt.assert_not_called()
        self.client.create_prompt_version.assert_not_called()

    def test_concurrent_console_edit_is_not_published(self):
        changed = copy.deepcopy(self.current)
        changed["variants"][0]["modelId"] = "unexpected-model"
        self.client.get_prompt.side_effect = [self.current, changed]
        self.client.get_paginator.return_value.paginate.return_value = [
            {"promptSummaries": []}
        ]
        with self.assertRaisesRegex(ValueError, "prompt_changed_during_sync"):
            sync_prompt(self.client, self.definition, prompt_id=PROMPT_ID)
        self.client.create_prompt_version.assert_not_called()

    def test_aws_failure_does_not_produce_a_release(self):
        self.client.get_prompt.side_effect = RuntimeError("AWS unavailable")
        with self.assertRaises(RuntimeError):
            sync_prompt(self.client, self.definition, prompt_id=PROMPT_ID)
        self.client.create_prompt_version.assert_not_called()


class StylePromptDefinitionTest(unittest.TestCase):
    def system(self, definition):
        return definition["variants"][0]["templateConfiguration"]["chat"]["system"]

    def test_guided_definition_is_unchanged(self):
        default = prompt_definition("diary-dev", CONFIGURATION)
        self.assertEqual(
            prompt_definition("diary-dev", CONFIGURATION, "guided"), default
        )
        self.assertEqual(self.system(default)[0]["text"], POLICY)

    def test_cache_checkpoint_covers_only_the_shared_policy(self):
        for style in ("guided", "listening", "comforting"):
            name = f"diary-dev-{style}"
            original = self.system(prompt_definition(name, CONFIGURATION, style))
            enabled = dict(CONFIGURATION, cachePolicyPrefix=True)
            blocks = self.system(prompt_definition(name, enabled, style))
            self.assertEqual(
                blocks,
                [*original[:2], {"cachePoint": {"type": "default"}}, *original[2:]],
            )
            self.assertTrue(all("{{" not in block["text"] for block in blocks[:2]))
            self.assertIn("{{memory_context}}", blocks[3]["text"])

    def test_style_definitions_carry_style_policy(self):
        for style in ("listening", "comforting"):
            with self.subTest(style=style):
                definition = prompt_definition(
                    f"diary-dev-{style}", CONFIGURATION, style
                )
                self.assertEqual(self.system(definition)[0]["text"], policy_for(style))
                self.assertNotEqual(
                    definition_digest(definition),
                    definition_digest(prompt_definition("diary-dev", CONFIGURATION)),
                )

    def test_style_prompt_needs_its_own_name(self):
        with self.assertRaisesRegex(
            ValueError, "style_prompt_name_must_end_with_style"
        ):
            prompt_definition("diary-dev", CONFIGURATION, "listening")
        with self.assertRaisesRegex(ValueError, "invalid_conversation_style"):
            prompt_definition("diary-dev-quick", CONFIGURATION, "quick")

    def test_dry_run_reports_style_without_aws(self):
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(
                main(
                    [
                        "--name",
                        "diary-dev-listening",
                        "--style",
                        "listening",
                        "--dry-run",
                    ]
                ),
                0,
            )
        result = json.loads(out.getvalue())
        self.assertEqual(result["style"], "listening")
        self.assertTrue(result["dryRun"])


if __name__ == "__main__":
    unittest.main()
