"""모바일과 Python 대상 연결 프롬프트 계약이 달라지지 않도록 검사한다."""

import argparse
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from privmask.link_options import add_link_options
from privmask.linking import SYSTEM, LocalLinkJudge


class MobileLinkContractTest(unittest.TestCase):
    def test_cuda_replay_and_android_jni_use_the_same_native_decoder(self):
        repo = Path(__file__).parents[2]
        # Keep tokenization, grammar selection and KV serialization out of the
        # platform adapters. Testing matching output alone cannot detect a fork.
        for source in (
            repo / "ai/benchmark/identity_prefix_grammar.cpp",
            repo / "app/modules/local-identity/android/src/main/cpp/local_identity.cpp",
        ):
            with self.subTest(adapter=source.name):
                adapter = source.read_text(encoding="utf-8")
                self.assertIn('#include "qwen-identity.hpp"', adapter)
                self.assertIn("::decode(", adapter)
                self.assertNotRegex(
                    adapter,
                    r"\bllama_(?:tokenize|sampler_sample|get_logits_ith|state_seq_(?:set|get)_data)\s*\(",
                )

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

    @unittest.skipUnless(
        shutil.which("cmake"), "CMake required to generate the native allowlist"
    )
    def test_native_prefix_allowlist_contains_only_the_packaged_system_strings(self):
        module = Path(__file__).parents[2] / "app/modules/local-identity"
        contract = json.loads(
            (module / "link-contract.json").read_text(encoding="utf-8")
        )
        generator = module / "native/public-prefix-contract.cmake"
        with tempfile.TemporaryDirectory() as output:
            subprocess.run(["cmake", "-P", str(generator)], cwd=output, check=True)
            header = (Path(output) / "public-prefix-contract.hpp").read_text(
                encoding="utf-8"
            )
        policies = re.findall(r'R"IDPOLICY\((.*?)\)IDPOLICY"', header, re.DOTALL)
        self.assertEqual(
            policies,
            [
                contract["system"],
                contract["system"] + "\n" + contract["inputGuide"],
                contract["compactSystem"],
            ],
        )
