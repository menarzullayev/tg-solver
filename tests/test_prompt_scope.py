"""Owner decisions of 2026-11-08 on the solve prompt; each test fails if the old rule comes back."""

import unittest
from pathlib import Path

SOLVE = (Path(__file__).resolve().parent.parent / "prompts" / "solve.md").read_text(
    encoding="utf-8"
)
VERIFY = (Path(__file__).resolve().parent.parent / "prompts" / "verify.md").read_text(
    encoding="utf-8"
)

TRIAGE = (Path(__file__).resolve().parent.parent / "prompts" / "triage.md").read_text(
    encoding="utf-8"
)


class ScopeTest(unittest.TestCase):
    def test_every_visible_problem_is_solved_when_none_is_named(self):
        self.assertIn(
            "If they name none,\n   solve every problem of the request that is visible", SOLVE
        )
        self.assertNotIn("solve only the one the person asked about", SOLVE)

    def test_an_asked_check_of_a_right_solution_gets_a_confirmation(self):
        self.assertIn("put a short confirmation in `message`", SOLVE)
        self.assertNotIn(
            '"solution_is_correct" with an empty `message`: nothing will be posted', SOLVE
        )
        self.assertIn('If the mode is "confirm"', VERIFY)

    def test_an_exam_sheet_is_never_a_reason_to_refuse(self):
        # oliy_matematika_tv 2746157: an "oraliq nazorat" sheet was refused at the solve stage
        self.assertIn("A task from a test,\n  exam or control-work sheet is not such a case", SOLVE)

    def test_the_title_names_the_topic(self):
        # the title is listed under later answers as the problem's name (owner decision of 2026-11-09)
        fmt = (Path(__file__).resolve().parent.parent / "prompts" / "format.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("a short title that names the topic, not only a number", fmt)

    def test_a_drawing_request_is_answered_with_the_drawing(self):
        self.assertIn(
            'as a drawing ("chizmasi bilan ko\'rsating",\n"rasmini chizib bering") is a "task" too',
            TRIAGE,
        )
        self.assertIn("set `drawing_only` true", SOLVE)
        self.assertIn("Do not\nrepeat the whole solution", SOLVE)

    def test_a_disputed_answer_is_checked_again(self):
        self.assertIn('is a "task": that answer is\nchecked again', TRIAGE)
        self.assertIn(
            "set `disputed` true and solve the disputed problem again from scratch", SOLVE
        )


if __name__ == "__main__":
    unittest.main()
