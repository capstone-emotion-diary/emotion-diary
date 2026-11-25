"""모바일과 Python 대상 연결 프롬프트 계약이 달라지지 않도록 검사한다."""

import argparse
import json
import unittest
from pathlib import Path

from privmask.link_options import add_link_options
from privmask.linking import SYSTEM, LocalLinkJudge


class MobileLinkContractTest(unittest.TestCase):
    def test_production_default_uses_evaluated_input_format(self):
        parser = argparse.ArgumentParser()
        add_link_options(parser)
        self.assertEqual(parser.parse_args([]).link_wire_format, "input")
        self.assertEqual(parser.parse_args([]).link_model, "Qwen3-4B-Q4_K_M")
        for mode in ("compact", "legacy"):
            self.assertEqual(
                parser.parse_args(["--link-wire-format", mode]).link_wire_format,
                mode,
            )
        self.assertEqual(
            LocalLinkJudge().identity, LocalLinkJudge(wire_format="input").identity
        )
        self.assertEqual(
            len(
                {
                    LocalLinkJudge(wire_format=mode).identity
                    for mode in ("legacy", "input", "compact")
                }
            ),
            3,
        )

    def test_shared_system_prompt_and_limits(self):
        path = (
            Path(__file__).parents[2] / "app/modules/local-identity/link-contract.json"
        )
        contract = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(contract["system"], SYSTEM)
        self.assertEqual(contract["maxMentions"], 8)
        self.assertEqual(contract["maxOutputTokens"], 768)
        self.assertEqual(contract["maxTextCodePoints"], 2200)
