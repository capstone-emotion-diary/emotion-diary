import json
import unittest
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from privmask.link_wire import (
    compact_grammar,
    compact_input,
    decode,
    encode,
    proof_spans,
)
from privmask.protocol import PrivacyError

APP = Path(__file__).resolve().parents[2] / "app"


class CompactIdentityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(
            (APP / "tests/fixtures/compact-identity.json").read_text(encoding="utf-8")
        )
        cls.bundle = cls.fixture["bundle"]

    def test_input_keeps_each_mentions_evidence_and_rank(self):
        data = compact_input(self.bundle)
        self.assertEqual(data["people"], self.fixture["people"])
        self.assertEqual(data["quotes"], self.fixture["quotes"])
        self.assertEqual(data["text"], self.bundle["text"])
        for before, after, expected in zip(
            self.bundle["mentions"],
            data["mentions"],
            self.fixture["candidateRows"],
            strict=True,
        ):
            self.assertEqual(after, {**before, "candidates": expected})

    def test_output_recovers_correct_homonym_and_same_mention_window(self):
        self.assertEqual(compact_grammar(self.bundle), self.fixture["grammar"])
        result = decode(self.fixture["answer"], self.bundle, "compact")
        self.assertEqual(result, self.fixture["expected"])
        first, _, second, pronoun = result["decisions"]
        self.assertIn("졸업작품", first["evidence"])
        self.assertNotIn("회사", first["evidence"])
        self.assertIn("회사", second["evidence"])
        self.assertNotIn("졸업작품", second["evidence"])
        self.assertEqual(pronoun["target"], second["mention_id"])
        self.assertNotEqual(first["target"], second["target"])

    def test_rejects_invalid_rank_type_evidence_and_forward_references(self):
        for at, invalid in [
            (0, ["existing", 1, 1]),
            (0, ["existing", "민수#3", 1]),
            (0, ["existing", "다른이름#1", 1]),
            (0, ["mention", 3, 1]),
            (0, ["existing", True, 1]),
            (0, ["existing", "민수#1", True]),
            (0, ["existing", "민수#1", 3]),
            (0, ["existing", "민수#1", 0]),
            (1, ["existing", "민수#1", 1]),
            (2, ["mention", 2, 1]),
            (3, ["hold", 0, 0]),
            (3, ["hold", 0, 1]),
        ]:
            with self.subTest(at=at, invalid=invalid):
                rows = deepcopy(self.fixture["answer"])
                rows[at] = invalid
                with self.assertRaisesRegex(PrivacyError, "invalid_link_decision"):
                    decode(rows, self.bundle, "compact")
        with self.assertRaisesRegex(PrivacyError, "invalid_link_coverage"):
            decode([], self.bundle, "compact")

    def test_quoted_and_truncated_names_resolve_by_exact_local_label(self):
        # 24 Unicode code points, including delimiters, an astral character and Hangul jamo.
        shared = '#"\\\n가' + "😀" * 18
        self.assertEqual(len(shared), 24)
        bundle = deepcopy(self.bundle)
        people = bundle["mentions"][0]["candidates"]
        for i, candidate in enumerate(people):
            candidate["canonical"] = shared + str(i)
        label = shared + "#2"
        self.assertTrue(
            compact_input(bundle)["mentions"][0]["candidates"][1][0].startswith(
                label + " · "
            )
        )
        grammar_literal = json.dumps(
            json.dumps(["existing", label], ensure_ascii=False, separators=(",", ":"))[
                :-1
            ]
            + ",",
            ensure_ascii=False,
        )
        self.assertIn(grammar_literal, compact_grammar(bundle).splitlines()[1])
        rows = deepcopy(self.fixture["answer"])
        rows[0] = ["existing", label, 2]
        self.assertEqual(
            decode(rows, bundle, "compact")["decisions"][0]["target"], "work"
        )
        rows[2] = rows[0]  # This expression still only offers 민수#1 and 민수#2.
        with self.assertRaisesRegex(PrivacyError, "invalid_link_decision"):
            decode(rows, bundle, "compact")

    def test_long_name_preserves_legacy_bounded_evidence(self):
        text = "😀" + "가" * 170
        mention = {"start": 1, "end": 171}
        self.assertEqual(proof_spans(text, mention), {1: (1, 161)})

    def test_compact_budget_counts_final_escaped_model_input(self):
        bundle = {"text": "얼굴 < 이름", "mentions": []}
        prompt = encode(bundle, "compact")[1]
        self.assertNotIn("<", prompt)
        self.assertEqual(json.loads(prompt)["text"], bundle["text"])
        bundle["text"] = "<" * 1800
        for mode in ("compact", "input"):
            with self.assertRaisesRegex(PrivacyError, "link_prompt_budget_exceeded"):
                encode(bundle, mode)

    def test_ablations_keep_the_unmodified_side_and_use_the_mobile_prompt(self):
        legacy = encode(self.bundle, "legacy")
        packed = encode(self.bundle, "input")
        short = encode(self.bundle, "output")
        both = encode(self.bundle, "compact")
        self.assertEqual(packed[1], both[1])
        self.assertEqual(short[1], legacy[1])
        self.assertEqual(packed[2], legacy[2])
        self.assertEqual(both[2], short[2])
        contract = json.loads(
            (APP / "modules/local-identity/link-contract.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(both[0], contract["compactSystem"])
        self.assertEqual(packed[0], contract["system"] + "\n" + contract["inputGuide"])
        self.assertEqual(
            {
                key: sha256(value.encode()).hexdigest()
                for key, value in zip(
                    ("system", "prompt", "grammar"), packed, strict=True
                )
            },
            self.fixture["inputSha256"],
        )
