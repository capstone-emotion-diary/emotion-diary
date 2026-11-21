"""Regression coverage for issue #17: exclude tokens from topic/lexical words."""

import unittest

from conversation.context import active_people, topic_overlap, topic_words
from conversation.memory import related_entities, terms


class TokenWordsTest(unittest.TestCase):
    def test_all_token_types_and_ids_are_removed(self):
        for prefix in ("PERSON", "ORG", "PHONE", "EMAIL"):
            for number in ("001", "999", "12345"):
                for extract in (topic_words, terms):
                    with self.subTest(
                        prefix=prefix, number=number, function=extract.__name__
                    ):
                        self.assertEqual(extract(f"[{prefix}_{number}]"), set())
                        self.assertEqual(
                            extract(f"[{prefix}_{number}] Python"), {"python"}
                        )

    def test_token_does_not_create_false_topic_overlap(self):
        for other in ("001", "999"):
            with self.subTest(other=other):
                self.assertFalse(
                    topic_overlap(
                        "[PERSON_001]과 점심을 먹었어.",
                        f"[PERSON_{other}]과 수학 시험을 봤어.",
                    )
                )

    def test_plain_words_outside_tokens_remain(self):
        text = "PERSON ORG PHONE EMAIL 001 Python"
        self.assertEqual(
            topic_words(text), {"person", "org", "phone", "email", "python"}
        )
        self.assertEqual(
            terms(text), {"person", "org", "phone", "email", "001", "python"}
        )

    def test_real_common_topic_remains(self):
        self.assertTrue(
            topic_overlap(
                "[PERSON_001]과 점심을 먹었어.",
                "[PERSON_002]와 점심을 먹었어.",
            )
        )

    def test_person_filters_still_use_tokens(self):
        self.assertEqual(active_people("[PERSON_001]과 점심", []), {"[PERSON_001]"})
        self.assertTrue(related_entities({"[PERSON_001]"}, {"[PERSON_001]"}))
        self.assertFalse(
            related_entities(
                {"[PERSON_001]", "[ORG_001]"},
                {"[PERSON_002]", "[ORG_001]"},
            )
        )


if __name__ == "__main__":
    unittest.main()
