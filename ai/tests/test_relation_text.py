import json
import unittest
from pathlib import Path

from privmask.relation_text import (
    canonical_relation,
    contains_relation,
    extract_relation,
    without_relation,
)

ROOT = Path(__file__).resolve().parents[2]


class RelationLanguageTest(unittest.TestCase):
    def test_handset_and_python_use_the_same_language(self):
        pc = ROOT / "ai/privmask/relation-language.json"
        phone = ROOT / "app/modules/local-identity/relation-language.json"
        self.assertEqual(json.loads(pc.read_bytes()), json.loads(phone.read_bytes()))

    def test_user_assertions_and_qualifiers(self):
        fixture = ROOT / "app/tests/fixtures/profile-relation-text.json"
        for text, name, expected in json.loads(fixture.read_bytes()):
            with self.subTest(text=text, name=name):
                start = text.index(name)
                self.assertEqual(
                    extract_relation(text, start, start + len(name)),
                    tuple(expected) if expected else None,
                )

    def test_projection_keeps_distinct_relationships(self):
        label = "대학교 친구 · 회사 동료"
        self.assertEqual(canonical_relation("직장 동료"), "회사 동료")
        self.assertTrue(contains_relation(label, "대학 친구"))
        self.assertFalse(contains_relation(label, "친구"))
        self.assertEqual(without_relation(label, "대학 친구").strip(), "· 회사 동료")
