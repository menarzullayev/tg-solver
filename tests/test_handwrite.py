"""Replies as handwritten notebook pages (prototype of 2026-11-04)."""

import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from tgsolver.modules.drawing.infrastructure import handwrite as hw
from tgsolver.modules.drawing.infrastructure.handwrite import blocks, normalize


class NormalizeTest(unittest.TestCase):
    def test_tex_mathtext_does_not_know_is_rewritten(self):
        cases = {
            r"\tfrac{1}{2}": r"\dfrac{1}{2}",
            r"\frac95 i": r"\dfrac{9}{5} i",
            r"\sqrt3+8i": r"\sqrt{3}+8i",
            r"|x|\ge\varepsilon": r"|x|\geq\varepsilon",
            r"\big(a\big)": "(a)",
            r"\operatorname{Res}_{2i}": r"\mathrm{Res}_{2i}",
            r"\displaystyle\int_0^1": r"\int_0^1",
            r"x\,\mathrm{tg}\,y": r"x\ \mathrm{tg}\ y",
        }
        for tex, want in cases.items():
            self.assertEqual(normalize(tex), want, tex)

    def test_spacing_at_the_ends_never_leaves_a_lone_backslash(self):
        # "-\,E\;\Rightarrow\;" once became "-\ E\ \Rightarrow\" and "$...\$" was drawn as raw text
        for tex in (r"-\,E\;\Rightarrow\;", r"\;x=1\,", r"\quad y"):
            out = normalize(tex)
            self.assertFalse(out.endswith("\\"), out)
            self.assertFalse(out.startswith("\\ "), out)

    def test_a_formula_is_measured_as_maths_not_as_text(self):
        hw._setup()
        page = hw.Page()
        self.addCleanup(hw.plt.close, page.fig)
        for tex in (r"-\,E\;\Rightarrow\;", r"\frac95", r"x\ge 1"):
            box = hw.math_boxes(page, tex, 15)[0]
            self.assertNotIn(
                "\\",
                box.s.replace("$", "")
                .replace(r"\Rightarrow", "")
                .replace(r"\dfrac", "")
                .replace(r"\geq", "")
                .replace("\\ ", ""),
                box.s,
            )
            self.assertTrue(box.s.startswith("$") and not box.s.endswith("\\$"), box.s)


class BlocksTest(unittest.TestCase):
    def test_structure(self):
        md = (
            "# Sarlavha\n\n**Shart.** $x=1$ bo'lsin.\n\n---\n\n$$A=\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}$$\n\n"
            "<details>\n<summary>Tekshirish</summary>\n\n- birinchi\n- ikkinchi\n\n</details>\n\n"
            "<table bordered compact>\n<tr><th>x</th><td>1</td></tr>\n</table>\n\n"
            "![chizma](tg://photo?id=f1)\n\n## Javob\n\n$x=1$"
        )
        kinds = [k for k, _ in blocks(md)]
        self.assertEqual(
            kinds,
            [
                "head1",
                "para",
                "display",
                "head3",
                "para",
                "para",
                "table",
                "image",
                "head2",
                "para",
            ],
        )
        self.assertNotIn("---", [p for k, p in blocks(md) if k == "para"])  # a rule is not text

    def test_a_display_formula_with_text_on_its_line_is_drawn_inline(self):
        # Kimyo_Sertifikat_Chat 784748: "$$\omega=588/735=0.8=80\%$$ ✅" became raw LaTeX on the page
        md = "Tekshirish:\n\n$$\\omega=588/735=0.8=80\\%$$ ✅\n\nva $$x=1$$ bo'ladi."
        paras = [p for k, p in blocks(md) if k == "para"]
        self.assertIn("$\\omega=588/735=0.8=80\\%$ ✅", paras)
        self.assertIn("va $x=1$ bo'ladi.", paras)
        self.assertFalse(any("$$" in p for p in paras), paras)
        self.assertEqual([k for k, _ in blocks("$$x=1$$")], ["display"])  # alone it stays a display
        hw.FALLBACKS.clear()
        with tempfile.TemporaryDirectory() as d:
            hw.render(md, Path(d) / "p")
        self.assertEqual(hw.FALLBACKS, [])

    def test_a_marker_inside_a_display_formula_is_drawn_as_a_marker(self):
        # icc_kimyo_guruh 2650751: "$$4x=20\Rightarrow ==x=5==$$" showed "= = x = 5 = =" on the page
        md = "$$4x=20\\Rightarrow ==x=5==$$"
        self.assertEqual(blocks(md), [("para", "$4x=20\\Rightarrow$ ==$x=5$==")])
        hw.FALLBACKS.clear()
        with tempfile.TemporaryDirectory() as d:
            hw.render(md, Path(d) / "p")
        self.assertEqual(hw.FALLBACKS, [])

    def test_matrices_are_split_out_of_a_formula(self):
        hw._setup()
        page = hw.Page()
        self.addCleanup(hw.plt.close, page.fig)
        boxes = hw.math_boxes(page, r"\Delta=\begin{vmatrix}1&2\\3&4\end{vmatrix}=-2", 15)
        self.assertEqual([type(b).__name__ for b in boxes], ["Text", "Matrix", "Text"])
        self.assertEqual(len(boxes[1].cells), 2)


class RenderTest(unittest.TestCase):
    def test_a_long_reply_flows_onto_more_pages(self):
        md = (
            "# Uzun\n\n"
            + "\n\n".join(f"$$x_{{{i}}}=\\dfrac{{{i}}}{{2}}$$" for i in range(160))
            + "\n\n## Javob\n\n$x=1$"
        )
        with tempfile.TemporaryDirectory() as d:
            before = len(hw.FALLBACKS)
            pages = hw.render(md, Path(d) / "r", date="04.11.2026")
            self.assertGreater(len(pages), 1)
            self.assertTrue(all(p.exists() and p.stat().st_size > 20000 for p in pages))
            self.assertEqual(len(hw.FALLBACKS), before)


class SharedLineTest(unittest.TestCase):
    """Decision of 2026-11-08: pages were half empty because every short formula took a full line;
    short consecutive formulas now share a line, and a "=…" line follows the formula it continues."""

    def lines(self, texs):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w = hw.Writer(Path(tmp.name) / "p")
        self.addCleanup(lambda: hw.plt.close("all"))
        got = []
        w.line = lambda boxes, indent=0.0: got.append(boxes)
        w.displays(texs, hw.INK)
        return got

    def test_short_formulas_share_a_line(self):
        got = self.lines([r"M_{31}=8", r"M_{32}=-15", r"M_{33}=12"])
        self.assertEqual(len(got), 1)
        self.assertEqual(sum(isinstance(b, hw.Gap) for b in got[0]), 2)

    def test_a_continuation_follows_closely(self):
        got = self.lines([r"M_{31}=-3+16-5", r"=8"])
        self.assertEqual(len(got), 1)
        self.assertFalse(any(isinstance(b, hw.Gap) for b in got[0]))  # no wide gap before "=8"

    def test_long_formulas_keep_their_own_lines(self):
        long = r"\int_0^1 x^2\,dx+\int_0^1 x^3\,dx+\int_0^1 x^4\,dx+\int_0^1 x^5\,dx"
        self.assertEqual(len(self.lines([long, long])), 2)

    def test_pairing_can_be_switched_off(self):
        old = hw.PAIR_DISPLAYS
        hw.PAIR_DISPLAYS = False
        self.addCleanup(setattr, hw, "PAIR_DISPLAYS", old)
        self.assertEqual(len(self.lines([r"a=1", r"b=2"])), 2)


class UnknownTexTest(unittest.TestCase):
    """Replies 2746079 and 2746081 went out without pages because of one \\limits and one \\underline."""

    def test_commands_seen_in_real_answers_are_drawn_as_maths(self):
        for tex in (
            r"\lim\limits_{x\to\infty}\dfrac{2x^3-1}{x^3-6}",
            r"\underline{\lim}\limits_{n\to\infty}x_n",
            r"\overline{\lim}\limits_{n\to\infty}x_n",
            r"\lvert\vec a\rvert=\lvert\vec b\rvert",
            r"\boxed{\dfrac{1}{2}}",
            r"a\sim\boxed{x=1}",
            r"a\equiv b\pmod{3}",
            r"\sum\nolimits_{i}x_i",
            r"\mathrm{A\&B}",
            r"55\ldots59\equiv559\pmod 7",
            r"x\equiv3\pmod n",
            r"a\bmod b=1",  # fizika_masalayechim 104716
            r"x_{n+1}=x_n\left(1-\dfrac1{2^{n+1}}\right)",
            r"\sqrt[3]8",  # Milliy_Sertifikat_BMBA 1014562
            r"\dfrac{\dfrac12}{3}",
            r"\frac{1}{\sqrt2}",
            r"\dfrac\pi{2^{k}}",
            r"\mathbb R",
            r"A=\{1/n:\ n\in\mathbb N\}",
            r"\mathbb{Z}\subset\mathbb{Q}",
        ):  # oliy_matematika_tv 2746169
            with tempfile.TemporaryDirectory() as d:
                before = len(hw.FALLBACKS)
                self.assertTrue(hw.render(f"$${tex}$$", Path(d) / "r"), tex)
                self.assertEqual(hw.FALLBACKS[before:], [], tex)

    def test_a_formula_no_one_can_parse_costs_only_that_formula(self):
        # the failed measurement used to stay on the page and break saving it, losing every page
        with tempfile.TemporaryDirectory() as d:
            before = len(hw.FALLBACKS)
            pages = hw.render("Boshi $x=1$.\n\n$$\\nosuchcommand{x}+1$$\n\nOxiri.", Path(d) / "r")
            self.assertEqual(len(pages), 1)
            self.assertTrue(pages[0].stat().st_size > 20000)
            self.assertEqual(len(hw.FALLBACKS), before + 1)
            self.assertIn("nosuchcommand", hw.FALLBACKS[-1])

    def test_a_failed_measurement_leaves_nothing_on_the_page(self):
        hw._setup()
        page = hw.Page()
        self.addCleanup(hw.plt.close, page.fig)
        drawn = len(page.ax.texts)
        with self.assertRaises(Exception):
            page.measure(r"$\nosuchcommand{x}$", 15)
        self.assertEqual(len(page.ax.texts), drawn)

    def test_an_underline_reaches_across_the_whole_word(self):
        self.assertEqual(
            normalize(r"\underline{\lim}").count(r"\_"), 4
        )  # not one dash under one letter

    def test_formulas_in_table_cells_are_normalized_too(self):
        md = (
            "<table>\n<tr><td>$\\arccos\\frac{2}{\\sqrt7}$</td>"
            "<td>$\\lvert x\\rvert$</td></tr>\n</table>"
        )
        with tempfile.TemporaryDirectory() as d:
            before = len(hw.FALLBACKS)
            self.assertTrue(hw.render(md, Path(d) / "r"))
            self.assertEqual(hw.FALLBACKS[before:], [])

    def test_unwrap_handles_nested_groups_and_stops_at_an_unclosed_one(self):
        self.assertEqual(hw.unwrap(r"a\boxed{\dfrac{1}{2}}b", "boxed"), r"a\dfrac{1}{2}b")
        self.assertEqual(hw.unwrap(r"\boxed{x", "boxed"), r"\boxed{x")


class ArrayTest(unittest.TestCase):
    AUGMENTED = r"\left(\begin{array}{ccc|c}1&-2&-1&-1\\3&1&2&-4\\2&-3&-2&0\end{array}\right)"

    def test_an_augmented_matrix_is_a_matrix_with_its_bar(self):
        hw._setup()
        page = hw.Page()
        self.addCleanup(hw.plt.close, page.fig)
        before = len(hw.FALLBACKS)
        boxes = hw.math_boxes(page, r"A=" + self.AUGMENTED + r"\Rightarrow x=1", 15)
        self.assertEqual([type(b).__name__ for b in boxes], ["Text", "Matrix", "Text"])
        m = boxes[1]
        self.assertEqual((m.kind, m.bar, len(m.cells), len(m.cells[0])), ("pmatrix", 3, 3, 4))
        self.assertEqual(hw.FALLBACKS[before:], [])

    def test_the_brackets_decide_the_kind_and_no_bar_is_no_bar(self):
        for tex, kind in (
            (r"\left[\begin{array}{cc}1&2\end{array}\right]", "bmatrix"),
            (r"\left|\begin{array}{cc}1&2\end{array}\right|", "vmatrix"),
            (r"\begin{array}{cc}1&2\end{array}", "matrix"),
        ):
            self.assertIn("\\begin{" + kind + "}", hw.arrays_to_matrices(tex), tex)

    def test_a_ruled_array_renders(self):
        with tempfile.TemporaryDirectory() as d:
            before = len(hw.FALLBACKS)
            self.assertTrue(
                hw.render(
                    r"$$\begin{array}{c|c}\hline 1&2\\ \hline 3&4\end{array}$$", Path(d) / "r"
                )
            )
            self.assertEqual(hw.FALLBACKS[before:], [])


class PunctuationTest(unittest.TestCase):
    def test_a_lone_colon_never_starts_a_line(self):
        hw._setup()
        with tempfile.TemporaryDirectory() as d:
            w = hw.Writer(Path(d) / "r")
            drawn = []
            boxes = [hw.Text(w.page, "uzunso'z" * 6, hw.TEXT) for _ in range(2)] + [
                hw.Text(w.page, ":", hw.TEXT)
            ]
            for b in boxes:
                b.draw = lambda page, x, cy, rnd, b=b: drawn.append((b.s, cy))
            w.line(boxes)
            self.assertEqual(drawn[-1][1], drawn[-2][1])  # the same line as the word before it
            self.assertNotEqual(drawn[0][1], drawn[1][1])  # the long words did wrap
            hw.plt.close(w.page.fig)


if __name__ == "__main__":
    unittest.main()


class BraceTest(unittest.TestCase):
    """Decision of 2026-11-08: underbrace reached a group as raw LaTeX (Milliy_Sertifikat_BMBA/1014236)."""

    def test_underbrace_with_label_becomes_underset(self):
        from tgsolver.modules.drawing.infrastructure.handwrite import normalize

        self.assertEqual(
            normalize(r"\underbrace{99\ldots9}_{10\mathrm{\ ta}}"),
            r"\underset{10\mathrm{\ ta}}{99\ldots9}",
        )

    def test_overbrace_and_bare_underbrace(self):
        from tgsolver.modules.drawing.infrastructure.handwrite import normalize

        self.assertEqual(normalize(r"\overbrace{a+b}^{n}"), r"\overset{n}{a+b}")
        self.assertEqual(normalize(r"\underbrace{x}_2"), r"\underset{2}{x}")
        self.assertEqual(normalize(r"\underbrace{x}"), r"{x}")

    def test_underbrace_draws_without_fallback(self):
        import tempfile
        from pathlib import Path
        from tgsolver.modules.drawing.infrastructure import handwrite

        known = len(handwrite.FALLBACKS)
        with tempfile.TemporaryDirectory() as d:
            handwrite.render(
                r"$$A=9+99+\ldots+\underbrace{99\ldots9}_{10\mathrm{\ ta}}$$", Path(d) / "p"
            )
        self.assertEqual(handwrite.FALLBACKS[known:], [])


class FontChoiceTest(unittest.TestCase):
    """Owner's choice of 2026-11-10 (prototype page): MV Boli for Latin prose, Comic Sans MS for Cyrillic,
    Segoe Print for formulas; the bundled Patrick Hand only when a Windows font is missing."""

    def setUp(self):
        self.addCleanup(setattr, hw, "_ready", False)
        hw._ready = False

    def test_the_chosen_fonts_are_used_in_this_order(self):
        if not all(p.exists() for p in (hw.FONT, hw.CYRILLIC_FONT, hw.MATH_FONT)):
            self.skipTest("Windows fonts not installed")
        self.assertEqual(
            [p.name.lower() for p in hw.fonts()], ["mvboli.ttf", "comic.ttf", "segoepr.ttf"]
        )
        hw._setup()
        family = hw.plt.rcParams["font.family"]
        self.assertEqual(family[:3], ["MV Boli", "Comic Sans MS", "Segoe Print"])

    def test_cyrillic_comes_from_comic_sans_because_mv_boli_has_none(self):
        from fontTools.ttLib import TTFont

        if not hw.FONT.exists() or not hw.CYRILLIC_FONT.exists():
            self.skipTest("Windows fonts not installed")
        mv = TTFont(str(hw.FONT))["cmap"].getBestCmap()
        comic = TTFont(str(hw.CYRILLIC_FONT))["cmap"].getBestCmap()
        self.assertNotIn(ord("ж"), mv)  # so the second family is what draws Cyrillic
        self.assertTrue(all(ord(c) in comic for c in "жўЎшчЁ"))

    def test_a_missing_font_falls_back_to_the_bundled_one(self):
        with (
            unittest.mock.patch.object(hw, "FONT", Path("Z:/none/mvboli.ttf")),
            unittest.mock.patch.object(hw, "CYRILLIC_FONT", Path("Z:/none/comic.ttf")),
        ):
            prose, cyr, _ = hw.fonts()
        self.assertEqual((prose, cyr), (hw.BUNDLED, hw.BUNDLED))
        self.assertTrue(hw.BUNDLED.exists())

    def test_a_cyrillic_page_draws_without_raw_latex(self):
        hw.FALLBACKS.clear()
        md = "# Ҳосила\n\n**Шарт.** $f(x)=x^2$ функциянинг ҳосиласини топинг. Ўзгармас қолади.\n\n## Жавоб\n\n$f'(x)=2x$"
        with tempfile.TemporaryDirectory() as d:
            pages = hw.render(md, Path(d) / "c")
            self.assertEqual(len(pages), 1)
        self.assertEqual(hw.FALLBACKS, [])


class SignatureContrastTest(unittest.TestCase):
    """The signature and page numbers were #8a94a3, 2.98:1 on the paper (prototype page, 2026-11-10)."""

    @staticmethod
    def ratio(a, b):
        def lum(h):
            c = [int(h.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4)]
            c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

        hi, lo = sorted((lum(a), lum(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    def test_signature_grey_meets_wcag_aa(self):
        self.assertGreaterEqual(self.ratio(hw.SIGNATURE_INK, "#fdfcf6"), 4.5)

    def test_the_check_rejects_the_old_grey(self):
        self.assertLess(self.ratio("#8a94a3", "#fdfcf6"), 3.0)


class BaselineDotTest(unittest.TestCase):
    """MV Boli draws "." at half the x-height: "= 1." read as "= 1·" (prototype of 2026-11-10)."""

    @unittest.skipUnless(
        sys.platform == "win32",
        "needs the Windows MV Boli font at C:/Windows/Fonts (not on Linux CI)",
    )
    def test_prose_dots_move_to_the_baseline_and_formulas_keep_theirs(self):
        with unittest.mock.patch.object(hw, "FONT", Path(r"C:\Windows\Fonts\mvboli.ttf")):
            out = hw.baseline_dots("Demak, $f(x)=1.5$. 1. Hosilani 10.11.2026")
        self.assertEqual(out, "Demak, $f(x)=1.5$\u2024 1\u2024 Hosilani 10\u202411\u20242026")
        self.assertNotIn(".", out.replace("$f(x)=1.5$", ""))

    def test_other_fonts_keep_the_full_stop(self):
        with unittest.mock.patch.object(hw, "FONT", hw.BUNDLED):
            self.assertEqual(hw.baseline_dots("1. Hosilani."), "1. Hosilani.")

    def test_the_dot_leader_comes_from_a_font_that_draws_it_low(self):
        from fontTools.ttLib import TTFont
        from fontTools.pens.boundsPen import BoundsPen

        if not hw.FONT.exists() or not hw.CYRILLIC_FONT.exists():
            self.skipTest("Windows fonts not installed")
        self.assertNotIn(
            0x2024, TTFont(str(hw.FONT))["cmap"].getBestCmap()
        )  # so MV Boli never draws it
        t = TTFont(str(hw.CYRILLIC_FONT))
        gs = t.getGlyphSet()
        pen = BoundsPen(gs)
        gs[t["cmap"].getBestCmap()[0x2024]].draw(pen)
        self.assertLess(pen.bounds[3], 300)  # top of the dot near the baseline


class BaselineDotSpacingTest(unittest.TestCase):
    def test_a_lone_baseline_dot_sticks_to_the_word_before_it(self):
        # "$x=1$ ." drew a gap before the dot once "." became U+2024 (2026-11-10)
        self.assertIn(hw.DOT_LEADER, hw.PUNCTUATION)


class AnswerBoxTest(unittest.TestCase):
    """The boxed answer stays on one page (icc_kimyo_guruh 2649826, 2026-11-12: "b) 840 kJ" was left alone,
    with no box, on the last page)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    @staticmethod
    def text(filler, answer_lines):
        body = "\n\n".join(
            f"Qator {i}: bu yechimning oddiy matni, uni varaqqa yozamiz." for i in range(filler)
        )
        answer = "\n\n".join(f"{i + 1}) javob qatori {i}" for i in range(answer_lines))
        return f"# Masala\n\n{body}\n\n## Javob\n\n{answer}\n"

    def red_boxes(self, writer):
        return [
            sum(
                1
                for p in page.ax.patches
                if p.get_edgecolor()[:3] == hw.matplotlib.colors.to_rgb(hw.RED)
            )
            for page in writer.finished
        ]

    def split_filler(self):
        """The amount of text that makes a six-line answer run over the first page break (a heading keeps
        9 cells with it since 2026-12-08, so a three-line answer now always moves with its heading)."""
        for filler in range(5, 80):
            w = hw.Writer(self.dir / f"probe{filler}", seed=1)
            w.write(self.text(filler, 6))
            if w.answer_split:
                return filler
        self.fail("no text length splits the answer")

    def test_a_split_answer_is_moved_whole_to_the_next_page(self):
        filler = self.split_filler()
        again = hw.Writer(self.dir / "again", seed=1, answer_on_new_page=True)
        again.write(self.text(filler, 6))
        self.assertFalse(again.answer_split)
        self.assertEqual(sum(self.red_boxes(again)), 1)  # one box, on one page
        pages = hw.render(self.text(filler, 6), self.dir / "out", seed=1)
        self.assertEqual(
            sorted(p.name for p in self.dir.glob("out_*.png")), sorted(p.name for p in pages)
        )

    def test_an_answer_longer_than_a_page_keeps_its_box_on_every_page(self):
        # NEGATIVE: moving it cannot help, so it still breaks, but no part of it is left without a box
        w = hw.Writer(self.dir / "long", seed=1, answer_on_new_page=True)
        w.write(self.text(2, 60))
        self.assertTrue(w.answer_split)
        boxed = [n for n in self.red_boxes(w) if n]
        self.assertGreaterEqual(len(boxed), 2)

    def test_an_answer_that_fits_is_drawn_once(self):
        w = hw.Writer(self.dir / "short", seed=1)
        w.write(self.text(3, 3))
        self.assertFalse(w.answer_split)
        self.assertEqual(sum(self.red_boxes(w)), 1)
