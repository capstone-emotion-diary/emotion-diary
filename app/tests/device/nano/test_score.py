import json
import tempfile
import unittest
from pathlib import Path

from prepare_fixtures import prepare
from score import score_report


class DeviceScorerTest(unittest.TestCase):
    def setUp(self):
        self.source = (
            Path(__file__).resolve().parents[4]
            / "ai/evaluation/pipeline-selection/native-timing-requests.json"
        )
        self.refs = json.loads(self.source.read_bytes())
        self.ref = next(
            v for v in self.refs if v["case"] == "one" and v["format"] == "input"
        )
        self.m = json.loads(self.ref["prompt"])["mentions"][0]

    def trial(self, target, evidence):
        d = {
            "mention_id": self.m["mention_id"],
            "action": "link_existing",
            "target": target,
            "evidence": evidence,
        }
        sample = {
            "case": "one",
            "repetition": 0,
            "format": "short",
            "ok": True,
            "response": json.dumps({"decisions": [d]}),
        }
        return score_report({"state": "completed", "samples": [sample]}, self.refs)

    def test_restores_short_target_and_requires_full_coverage(self):
        result = self.trial("e1", self.m["surface"])
        self.assertTrue(result["samples"][0]["goldExact"])
        self.assertFalse(result["complete"])

    def test_unknown_target_or_invented_evidence_cannot_score(self):
        self.assertFalse(
            self.trial("e9999", self.m["surface"])["samples"][0]["validated"]
        )
        self.assertFalse(
            self.trial("e1", "fabricated evidence")["samples"][0]["validated"]
        )

    def test_fixture_asset_has_no_gold(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / "requests.json"
            prepare(self.source, dest)
            rows = json.loads(dest.read_bytes())
            self.assertEqual([r["case"] for r in rows], ["one", "three"])
            self.assertTrue(
                all(set(r) == {"case", "system", "full", "short"} for r in rows)
            )
            self.assertTrue(all("expected" not in r.get("short", {}) for r in rows))
