import json
import unittest
from pathlib import Path

from privmask.link_grammar import decision_grammar


class LinkGrammarTest(unittest.TestCase):
    def test_mobile_fixture_and_python_match(self):
        path = (
            Path(__file__).resolve().parents[2] / "app/tests/fixtures/link-grammar.json"
        )
        fixture = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(decision_grammar(fixture["bundle"]), fixture["grammar"])

    def test_reference_without_candidates_can_only_be_unresolved(self):
        grammar = decision_grammar(
            {
                "text": "걔가 왔다",
                "mentions": [
                    {
                        "mention_id": "m1",
                        "type": "PERSON",
                        "surface": "걔",
                        "start": 0,
                        "end": 1,
                        "candidates": [],
                    }
                ],
            }
        )
        self.assertIn("unresolved", grammar)
        for action in ("create_new", "link_existing", "link_mention"):
            self.assertNotIn(action, grammar)
