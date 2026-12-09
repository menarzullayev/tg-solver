"""UI decisions of 2026-11-09: a short message under the notebook pages, numbered pages with the title,
green markers on key results, page sizes for phones, and drawings that shrink onto a nearly full page."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tgsolver.modules.telegram.infrastructure import recent

from tgsolver.modules.drawing.infrastructure import handwrite as hw
from tgsolver.modules.telegram.domain.disclosure import NOTES
from tgsolver.modules.telegram.domain import recent_format

LONG = (
    "# Devorga tiralgan narvon\n\n**Shart.** Narvon devorga tiralgan.\n\n"
    + "\n\n".join(f"{k}. Qadam: ==$x_{k}={k}$== bo'ladi." for k in range(1, 70))
    + "\n\n<details>\n<summary>Tekshirish</summary>\n\n$$1=1$$\n\n</details>"
    + "\n\n## Javob\n\n$\\theta\\approx59^\\circ$\n\n> "
    + NOTES["uz"]
)


class ShortAnswerTest(unittest.TestCase):
    def test_the_message_shows_the_answer_and_collapses_the_rest(self):
        out = recent.short_answer(recent_format.unmark(LONG))
        visible = out.split("<details>")[0]
        self.assertIn("# Devorga tiralgan narvon", visible)
        self.assertIn("**Javob:** $\\theta\\approx59^\\circ$", visible)
        self.assertNotIn("Qadam", visible)  # the steps are in the collapsed text
        self.assertEqual(out.count("<details>"), 1)  # the inner section did not nest
        self.assertIn("**Tekshirish**", out)
        self.assertTrue(out.rstrip().endswith(NOTES["uz"]))
        self.assertNotIn("==", out)

    def test_no_answer_section_keeps_the_message_whole(self):
        text = "# Izoh\n\nShunchaki tushuntirish."
        self.assertEqual(recent.short_answer(text), text)


class PageTest(unittest.TestCase):
    def render(self, md, **kw):
        d = tempfile.mkdtemp()
        return hw.render(md, Path(d) / "p", **kw)

    def test_long_answers_get_page_numbers_and_the_title(self):
        written = []
        real = hw.Writer.save_all

        def spy(self):
            out = real(self)  # the numbers are drawn inside save_all
            for page in self.finished:
                written.append([t.get_text() for t in page.ax.texts])
            return out

        with mock.patch.object(hw.Writer, "save_all", spy):
            pages = self.render(LONG, date="09.11.2026")
        total = len(pages)
        self.assertGreater(total, 1)
        self.assertIn(f"1/{total}", written[0])
        self.assertIn(f"2/{total}", written[1])
        self.assertIn("Devorga tiralgan narvon", written[1])  # the title from page 2 on
        date = hw.baseline_dots("09.11.2026")  # MV Boli's dots are drawn low (2026-11-10)
        self.assertEqual(sum(date in w for w in written), 1)  # the date only once

    def test_a_short_answer_has_no_page_number(self):
        written = []
        real = hw.Writer.save_all
        with mock.patch.object(
            hw.Writer,
            "save_all",
            lambda self: (
                written.extend(t.get_text() for p in self.finished for t in p.ax.texts)
                or real(self)
            ),
        ):
            self.render("# Kichik\n\n**Shart.** 2+2.\n\n## Javob\n\n$4$")
        self.assertNotIn("1/1", written)

    def test_a_marked_result_gets_the_green_stroke(self):
        hw._setup()
        page = hw.Page()
        boxes = hw.inline_boxes(page, "Demak, ==$N_1=mg$== bo'ladi.", hw.TEXT)
        self.assertEqual([getattr(b, "mark", False) for b in boxes], [False, True, False])
        hw.plt.close(page.fig)

    def test_layouts(self):
        try:
            for name in ("a5", "phone"):
                hw.set_layout(name)
                self.assertLess(hw.W, 210)
                self.assertEqual(len(self.render("# A\n\n**Shart.** 1.\n\n## Javob\n\n$1$")), 1)
        finally:
            hw.set_layout("a4")
        self.assertEqual(hw.W, 210.0)


class DrawingFitTest(unittest.TestCase):
    def test_a_nearly_fitting_drawing_shrinks_onto_the_page(self):
        import matplotlib.pyplot as plt

        d = Path(tempfile.mkdtemp())
        fig = plt.figure(figsize=(4, 4))
        fig.savefig(d / "f.png")
        plt.close(fig)
        try:
            hw.set_layout("a5")
            w = hw.Writer(d / "p", figures={1: d / "f.png"})
            tallest = min(120.0, 0.45 * (hw.BOTTOM - hw.TOP))
            w.y = hw.BOTTOM - hw.CELL - 0.75 * tallest  # 75% of the drawing's room is left
            w.image(1)
            self.assertEqual(len(w.finished), 0)  # no new page for it
            self.assertLessEqual(w.y, hw.BOTTOM + hw.CELL)
            hw.plt.close(w.page.fig)
        finally:
            hw.set_layout("a4")

    def test_a_drawing_that_does_not_nearly_fit_starts_a_page(self):
        import matplotlib.pyplot as plt

        d = Path(tempfile.mkdtemp())
        fig = plt.figure(figsize=(4, 4))
        fig.savefig(d / "f.png")
        plt.close(fig)
        try:
            hw.set_layout("a5")
            w = hw.Writer(d / "p", figures={1: d / "f.png"})
            w.y = hw.BOTTOM - 3 * hw.CELL  # almost no room left
            w.image(1)
            self.assertEqual(len(w.finished), 1)
            for page in [*w.finished, w.page]:
                hw.plt.close(page.fig)
        finally:
            hw.set_layout("a4")


if __name__ == "__main__":
    unittest.main()
