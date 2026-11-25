"""대화 방식 평가 시나리오와 관찰 지표를 검증한다(실제 모델 호출 없음)."""

import json
import re
import unittest
from pathlib import Path

from scripts.evaluate_conversation import SURFACES, style_metrics, summarize

SCENARIOS = Path(__file__).parents[1] / "evaluation/conversation-styles.json"


def row(scenario, action, reply="네.", *, requests_question=False, status="ok"):
    return {
        "scenario": scenario,
        "status": status,
        "seconds": 1.0,
        "checks": {},
        "requests_question": requests_question,
        "response": {"action": action, "masked_reply": reply},
    }


class StyleScenarioFileTest(unittest.TestCase):
    def setUp(self):
        self.plans = json.loads(SCENARIOS.read_text(encoding="utf-8"))

    def test_every_turn_has_the_fields_the_runner_reads(self):
        allowed = {"label", "text", "expect", "checks", "requests_question"}
        labels = []
        for scenario, specs in self.plans.items():
            self.assertTrue(specs, scenario)
            for spec in specs:
                with self.subTest(label=spec.get("label")):
                    self.assertLessEqual(set(spec), allowed)
                    self.assertTrue(spec["text"].strip())
                    self.assertTrue(spec["expect"].strip())
                    labels.append(spec["label"])
        self.assertEqual(len(labels), len(set(labels)))

    def test_scenarios_use_no_names_or_tokens(self):
        # 평가 러너가 이름으로 가정하는 표면형과 마스킹 토큰을 쓰지 않는다.
        text = json.dumps(self.plans, ensure_ascii=False)
        self.assertIsNone(re.search(SURFACES, text))
        self.assertIsNone(re.search(r"\[[A-Z]+_\d{3}\]", text))
        self.assertNotRegex(text, r"\d{2,3}-\d{3,4}-\d{4}|@")

    def test_explicit_question_requests_are_marked(self):
        marked = [
            spec["label"]
            for specs in self.plans.values()
            for spec in specs
            if spec.get("requests_question")
        ]
        self.assertEqual(marked, ["ask_me"])


class StyleMetricsTest(unittest.TestCase):
    def test_counts_unrequested_and_consecutive_questions(self):
        rows = [
            row("a", "ask_followup", "뭐 했어요?"),
            row("a", "ask_followup", "어디서요?"),
            row("a", "respond"),
            row("b", "ask_followup", "무슨 일 있었어요?", requests_question=True),
            row("c", "ask_followup", "그래서요?"),
            row("c", "respond", "그랬군요?"),
            row("c", "ask_followup", status="error"),
        ]
        self.assertEqual(
            style_metrics(rows),
            {
                "ask_followup_turns": 4,
                "ask_followup_ratio": round(4 / 6, 3),
                "unrequested_ask_followup": 3,
                "unrequested_question_mark_endings": 4,
                "consecutive_ask_followup": 1,
            },
        )

    def test_questions_across_scenarios_are_not_consecutive(self):
        rows = [row("a", "ask_followup"), row("b", "ask_followup")]
        self.assertEqual(style_metrics(rows)["consecutive_ask_followup"], 0)

    def test_empty_report(self):
        self.assertIsNone(style_metrics([])["ask_followup_ratio"])

    def test_summary_records_style(self):
        report = {
            "rows": [row("a", "respond")],
            "aws_calls": [],
            "style": "comforting",
        }
        summary = summarize(report)
        self.assertEqual(summary["style"], "comforting")
        self.assertEqual(summary["style_metrics"]["unrequested_ask_followup"], 0)
        self.assertEqual(summarize({"rows": [], "aws_calls": []})["style"], "guided")


if __name__ == "__main__":
    unittest.main()
