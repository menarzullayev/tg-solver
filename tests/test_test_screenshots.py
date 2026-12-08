"""Decision of 2026-11-08 (owner): screenshots from a test or exam are answered. People post
them after the test, often a screenshot taken while it ran, to ask where they went wrong.
The short-lived "running test is not a task" rule (5eed11d) must not come back."""

import unittest
from pathlib import Path

TRIAGE = (Path(__file__).resolve().parent.parent / "prompts" / "triage.md").read_text(
    encoding="utf-8"
)


class TestScreenshotRuleTest(unittest.TestCase):
    def test_test_screenshots_are_tasks(self):
        self.assertIn('A question from a test or exam screenshot is an ordinary "task"', TRIAGE)

    def test_no_running_test_ban(self):
        for phrase in ("still being taken", "is cheating"):
            self.assertNotIn(phrase, TRIAGE)
