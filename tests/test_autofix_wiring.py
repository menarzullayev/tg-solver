"""DECISION-006 T4 wired into Service.process: lint -> autofix -> re-lint -> only then the (Sonnet) repair."""

import tempfile
import unittest
from pathlib import Path

from wiring import Base

from tgsolver.modules.checks.domain.autofix import autofix
from tgsolver.modules.checks.domain.lint import lint_reply
from tgsolver.modules.drawing.infrastructure import handwrite as hw

WIDE = r"x_1 = 3 + 4 + 5 + 6 + 7 + 8 + 9 + 10 + 11 + 12 = 75 \approx 74.9 \Rightarrow x = 7.5 \Rightarrow y = 15"
FIXABLE = "# Misol\n\n**Shart.** Hisoblang.\n\n## Yechim\n\n$$" + WIDE + "$$\n\n## Javob\n\n$y=15$"
# a table row too wide for the phone: autofix never touches tables, so only the model repair can fix this
UNFIXABLE = (
    "# Misol\n\n**Shart.** Hisoblang.\n\n<table compact><tr><th>aaaaaaaaaa</th><th>bbbbbbbbbb</th>"
    "<th>cccccccccc</th><th>dddddddddd</th></tr></table>\n\n## Javob\n\n$y=15$"
)
REPAIRED = "# Misol\n\n**Shart.** Hisoblang.\n\n## Javob\n\n$y=15$"


class AutofixInProcessTest(Base):
    def test_the_fixture_really_fails_lint_and_is_fixable(self):
        self.assertTrue(lint_reply(FIXABLE, "uz"))
        fixed, changes = autofix(FIXABLE)
        self.assertTrue(changes)
        self.assertEqual(lint_reply(fixed, "uz"), [])
        self.assertTrue(lint_reply(UNFIXABLE, "uz"))
        self.assertEqual(autofix(UNFIXABLE)[0], UNFIXABLE)

    def test_a_fixable_reply_needs_no_model_repair(self):
        self.llm.solve = [self.llm.solved(FIXABLE)]
        self.process()
        self.assertNotIn("repair", self.llm.names())  # the model was not called
        self.assertEqual(self.job()["outcome"], "replied")
        c = self.svc.counters
        self.assertEqual(
            (c["lint_failed_before"], c["fixed_by_autofix"], c["still_failing"]), (1, 1, 0)
        )
        self.assertEqual(c["repair_called"], 0)
        # what the checker saw and what was posted is the autofixed text
        verify_user = next(x["user"] for x in self.llm.calls if x["name"] == "verify")
        self.assertIn(r"$$\approx 74.9", verify_user)
        posted = self.tg.texts(self.svc.me) + self.tg.texts("grp")
        self.assertTrue(any(r"$$\approx 74.9" in t for t in posted))

    def test_autofix_stats_are_logged_for_each_reply(self):
        self.llm.solve = [self.llm.solved(FIXABLE)]
        with self.assertLogs("tgsolver", "INFO") as cm:
            self.process()
        text = "\n".join(cm.output)
        self.assertIn("autofix_stats", text)
        self.assertIn("'fixed_by_autofix': 1", text)
        self.assertIn("counters", text)

    def test_what_autofix_cannot_fix_goes_to_a_sonnet_repair_not_the_solve_model(self):
        self.llm.solve = [self.llm.solved(UNFIXABLE)]
        self.llm.repair = [REPAIRED]
        self.process()
        repair = next(x for x in self.llm.calls if x["name"] == "repair")
        solve = next(x for x in self.llm.calls if x["name"] == "solve")
        self.assertEqual(repair["model"], "sonnet")
        self.assertEqual(solve["model"], "opus")
        self.assertEqual(repair["kw"], {"max_budget_usd": 0.3})
        c = self.svc.counters
        self.assertEqual(
            (
                c["lint_failed_before"],
                c["fixed_by_autofix"],
                c["still_failing"],
                c["repair_called"],
                c["repair_fixed"],
            ),
            (1, 0, 1, 1, 1),
        )

    def test_the_repair_model_comes_from_config(self):
        self.svc.cfg["models"] = {**self.svc.cfg["models"], "repair": "haiku"}
        self.llm.solve = [self.llm.solved(UNFIXABLE)]
        self.process()
        self.assertEqual(next(x for x in self.llm.calls if x["name"] == "repair")["model"], "haiku")

    def test_rollback_by_config_models_repair_equal_to_solve_model(self):
        self.svc.cfg["models"] = {**self.svc.cfg["models"], "repair": "opus"}
        self.llm.solve = [self.llm.solved(UNFIXABLE)]
        self.process()
        self.assertEqual(next(x for x in self.llm.calls if x["name"] == "repair")["model"], "opus")

    def test_autofix_can_be_switched_off(self):
        self.svc.cfg["autofix"] = False
        self.llm.solve = [self.llm.solved(FIXABLE)]
        self.process()
        self.assertIn("repair", self.llm.names())  # the old path: the model repairs

    def test_a_reply_that_passes_lint_is_untouched_and_counted(self):
        self.process()
        self.assertEqual(self.svc.counters["replies_linted"], 1)
        self.assertEqual(self.svc.counters["lint_failed_before"], 0)
        self.assertNotIn("repair", self.llm.names())

    def test_a_still_failing_reply_after_repair_is_drafted_not_posted(self):
        self.llm.solve = [self.llm.solved(UNFIXABLE)]
        self.llm.repair = [UNFIXABLE]
        self.process()
        self.assertEqual(self.job()["outcome"], "draft")
        self.assertIn("telefonga sig'maydi", self.job()["detail"])


class HandwrittenPagesTest(unittest.TestCase):
    """handwrite.blocks / render must work on autofixed output (consecutive `$$=...$$` display blocks)."""

    def test_autofixed_output_is_drawn_by_hand_without_raw_formulas(self):
        fixed, changes = autofix(FIXABLE)
        self.assertTrue(changes)
        self.assertEqual(
            [k for k, _ in hw.blocks(fixed)].count("display"), 2
        )  # the cut pieces are display blocks
        with tempfile.TemporaryDirectory() as d:
            before = len(hw.FALLBACKS)
            pages = hw.render(fixed, Path(d) / "p")
            self.assertTrue(pages)
            self.assertEqual(hw.FALLBACKS[before:], [])  # no formula fell back to plain text
            self.assertTrue(all(Path(p).stat().st_size > 1000 for p in pages))


if __name__ == "__main__":
    unittest.main()
