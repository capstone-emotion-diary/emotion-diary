"""모바일과 Python 대상 연결 프롬프트 계약이 달라지지 않도록 검사한다."""

import json
import unittest
from pathlib import Path

from privmask.linking import SYSTEM


class MobileLinkContractTest(unittest.TestCase):
    def test_shared_system_prompt_and_limits(self):
        path = (
            Path(__file__).parents[2] / "app/modules/local-identity/link-contract.json"
        )
        contract = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(contract["system"], SYSTEM)
        self.assertEqual(contract["maxMentions"], 8)
        self.assertEqual(contract["maxOutputTokens"], 768)
        self.assertEqual(contract["maxTextCodePoints"], 2200)
