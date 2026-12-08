"""tools/draft_eval.py (DECISION-004): blind runs must never see the draft, the classification must
follow the pre-registered rule, and the tool must not be able to reach Telegram."""

import unittest
from pathlib import Path

from tools import draft_eval as de

SRC = Path(de.__file__).read_text(encoding="utf-8")
DRAFT = "**Shart.** x + 12 = 20\n\n## Javob\n\nUNIQUE-DRAFT-MARKER x = 8"
CASE = {
    "case": 1,
    "chat": "g",
    "ids": [1],
    "created": 0,
    "gate": "checker",
    "detail": "tekshiruv: incorrect.",
    "draft": DRAFT,
    "checker": "x = 9",
    "chat_text": "<chat>\nNEW id=1 10:00 A: x+12=20\n</chat>",
    "images": [],
}


def fake_call(judge, seen):
    def call(model, system, text, schema, images, timeout):
        seen.append((model, text))
        if schema is de.JUDGE_SCHEMA:
            return judge
        return {"task_as_read": "x + 12 = 20", "independent_answer": "8", "confidence": 0.9}

    return call


def rec(**judge):
    base = {
        "blind_agree": True,
        "reference": "8",
        "draft": "right",
        "checker": "wrong",
        "same_reading": True,
        "note": "",
    }
    return {"case": 1, "judge": dict(base, **judge), "unreadable": False}


class Gates(unittest.TestCase):
    def test_each_gate_is_named_from_the_draft_reason(self):
        self.assertEqual(de.gate_of("tekshiruv: incorrect. x"), "checker")
        self.assertEqual(de.gate_of("shart o'zgartirildi: model ..."), "reading changed")
        self.assertEqual(de.gate_of("kimyo tekshiruvi: M(X)=1"), "chemistry")
        self.assertEqual(de.gate_of("varaqda formula chizilmadi: ..."), "page rendering")
        self.assertEqual(de.gate_of("ishonch past: 0.7"), "low confidence")

    def test_an_unknown_reason_is_not_forced_into_a_gate(self):
        self.assertEqual(de.gate_of("format telefonga sig'maydi"), "other")
        self.assertEqual(de.gate_of(None), "other")

    def test_checker_answer_is_read_from_the_reason(self):
        self.assertEqual(
            de.checker_answer("tekshiruv: incorrect. bad (tekshiruvchi javobi: x = 9)"), "x = 9"
        )
        self.assertEqual(de.checker_answer("shart o'zgartirildi: model"), "")


class Blindness(unittest.TestCase):
    def test_blind_runs_never_see_the_draft_and_the_judge_does(self):
        seen = []
        de.run_case(CASE, "opus", "sonnet", 10, call=fake_call(rec()["judge"], seen))
        solves = [t for m, t in seen if m == "opus"]
        judge = [t for m, t in seen if m == "sonnet"]
        self.assertEqual(len(solves), 2)
        self.assertTrue(all("UNIQUE-DRAFT-MARKER" not in t for t in solves))
        self.assertTrue(all("x = 9" not in t for t in solves))  # nor the checker's answer
        self.assertIn("UNIQUE-DRAFT-MARKER", judge[0])
        self.assertIn("x = 9", judge[0])

    def test_the_judge_input_holds_both_blind_answers(self):
        text = de.judge_input(
            CASE,
            [
                {"task_as_read": "a", "independent_answer": "7"},
                {"task_as_read": "b", "independent_answer": "8"},
            ],
        )
        self.assertIn("<blind_1>", text)
        self.assertIn("<blind_2>", text)


class Rule(unittest.TestCase):
    def test_right_and_wrong(self):
        self.assertEqual(de.outcome(rec()), "right")
        self.assertEqual(de.outcome(rec(draft="wrong")), "wrong")

    def test_partly_right_counts_as_wrong(self):
        self.assertEqual(de.outcome(rec(draft="partly")), "wrong")

    def test_disagreeing_blind_runs_never_decide(self):
        self.assertEqual(de.outcome(rec(blind_agree=False, draft="wrong")), "unclear")
        self.assertEqual(de.outcome(rec(blind_agree=False, draft="right")), "unclear")

    def test_unreadable_or_failed_cases_are_unclear(self):
        self.assertEqual(de.outcome(dict(rec(), unreadable=True)), "unclear")
        self.assertEqual(de.outcome({"case": 1, "error": "TimeoutExpired"}), "unclear")
        self.assertEqual(de.outcome(rec(draft="unclear")), "unclear")

    def test_report_counts_per_gate_and_keeps_unclear_out_of_the_share(self):
        cases = [dict(CASE, case=i, created=de.SINCE + 1) for i in (1, 2, 3)]
        results = [
            dict(rec(), case=1),
            dict(rec(draft="wrong"), case=2),
            dict(rec(blind_agree=False), case=3),
        ]
        rows = {r["gate"]: r for r in de.report(results, cases, days=3)}
        self.assertEqual(
            (rows["checker"]["right"], rows["checker"]["wrong"], rows["checker"]["unclear"]),
            (1, 1, 1),
        )
        self.assertAlmostEqual(rows["checker"]["wrong_share"], 0.5)
        self.assertAlmostEqual(rows["checker"]["drafts_per_day"], 1.0)
        self.assertAlmostEqual(rows["TOTAL"]["wrong_per_day"], 0.5)


class Safety(unittest.TestCase):
    def test_the_tool_cannot_reach_telegram_or_write_state(self):
        self.assertEqual(de.assert_no_network(SRC), [])

    def test_the_safety_check_catches_each_forbidden_use(self):
        for bad in (
            "McpClient()",
            "Service(cfg)",
            "db.execute('DELETE FROM jobs')",
            "import subprocess",
        ):
            self.assertNotEqual(de.assert_no_network(SRC + "\n" + bad), [], bad)


if __name__ == "__main__":
    unittest.main()
