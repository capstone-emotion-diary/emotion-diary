import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from benchmark.student_identity_data import choices, target_mask
from benchmark.student_identity_runtime import StudentOrQwenJudge


def bundle():
    return {
        "text": "유담을 만났다. 유담이 웃었다.",
        "mentions": [
            {
                "mention_id": "m1",
                "type": "PERSON",
                "start": 0,
                "end": 2,
                "surface": "유담",
                "candidates": [],
                "alias_overflow": False,
            },
            {
                "mention_id": "m2",
                "type": "PERSON",
                "start": 9,
                "end": 11,
                "surface": "유담",
                "candidates": [],
                "alias_overflow": False,
            },
        ],
    }


class IdentityStudentTests(unittest.TestCase):
    def test_second_new_group_must_link_to_first_mention(self):
        b = bundle()
        case = {
            "id": "synthetic",
            "registry": [],
            "new_canonicals": {"friend": "유담"},
            "mentions": [dict(m, target="friend") for m in b["mentions"]],
        }
        for i, valid_kind in enumerate(("new", "previous")):
            opts = choices(b, i)
            valid, reason = target_mask(case, b, i, opts)
            self.assertEqual(reason, "known")
            self.assertEqual(
                [o["kind"] for v, o in zip(valid, opts) if v], [valid_kind]
            )

    def test_single_uncertain_mention_falls_back_for_entire_diary(self):
        b = bundle()
        ses = SimpleNamespace(
            run=Mock(side_effect=[[np.array([10.0, 0.0])], [np.array([2.0, 2.0, 1.0])]])
        )
        back = SimpleNamespace(
            identity="synthetic", decide=Mock(return_value={"baseline": True})
        )
        wrapper = StudentOrQwenJudge(ses, "fake", 0.90, back)
        self.assertEqual(wrapper.decide(b), {"baseline": True})
        back.decide.assert_called_once_with(b)
        self.assertEqual(wrapper.route, "qwen")

    def test_checked_evidence_and_antecedent_were_supplied(self):
        b = bundle()
        ses = SimpleNamespace(
            run=Mock(
                side_effect=[[np.array([10.0, 0.0])], [np.array([10.0, 0.0, 0.0])]]
            )
        )
        back = SimpleNamespace(identity="synthetic", decide=Mock())
        wrapper = StudentOrQwenJudge(ses, "fake", 0.90, back)
        rows = wrapper.decide(b)["decisions"]
        self.assertEqual([r["action"] for r in rows], ["create_new", "link_mention"])
        self.assertEqual(rows[1]["target"], "m1")
        self.assertTrue(all(r["evidence"] in b["text"] for r in rows))
        back.decide.assert_not_called()
