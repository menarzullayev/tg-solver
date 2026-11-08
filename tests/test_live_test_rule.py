"""Decision of 2026-11-08: the service answered a screenshot of a running online test (TVfizika
211037, timer 1:17:43, "15/30 javob"). The triage prompt must keep telling the model that a test
still being taken is not a task, while a finished test in review mode still is.
Measured with the real model on six photos of that day: 6/6 (scratchpad triage_live.py)."""
import unittest
from pathlib import Path

TRIAGE = (Path(__file__).resolve().parent.parent / "prompts" / "triage.md").read_text(encoding="utf-8")


class LiveTestRuleTest(unittest.TestCase):
    def test_a_running_test_is_not_a_task(self):
        self.assertIn("a test or exam that is still being taken", TRIAGE)
        for sign in ("running timer", "15/30", "Keyingi"):
            self.assertIn(sign, TRIAGE)

    def test_a_finished_test_in_review_mode_is_still_a_task(self):
        self.assertIn("review mode", TRIAGE)
