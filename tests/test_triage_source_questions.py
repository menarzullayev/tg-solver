"""Owner decision of 2026-11-17 (DECISION-007, draft 22): a question that only asks which book/collection a problem is
from is "none" for triage, because a named source cannot be checked. A message that also asks to solve stays a task.
Measured on the real photo with Haiku: "qaysi to'plamdan" was a task with the old prompt, none with this one; the
controls ("shuni yechib bering", "qaysi kitob bu? va yechib bering") stayed tasks."""

from pathlib import Path

TRIAGE = (Path(__file__).resolve().parent.parent / "prompts" / "triage.md").read_text(
    encoding="utf-8"
)


def test_source_questions_are_none():
    low = TRIAGE.lower()
    assert "where a problem or text comes from" in low
    for phrase in ("qaysi kitob bu", "qaysi to'plamdan", "which book is this"):
        assert phrase in low


def test_a_source_question_with_a_request_to_solve_stays_a_task():
    assert 'asks to solve the problem, it is a "task"' in TRIAGE


def test_the_exam_screenshot_rule_is_untouched():
    assert "A question from a test or exam screenshot is an ordinary" in TRIAGE.replace("\n  ", " ")
