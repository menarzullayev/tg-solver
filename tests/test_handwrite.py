"""Replies as handwritten notebook pages (prototype of 2026-11-04)."""
import tempfile
import unittest
from pathlib import Path

from tgsolver import handwrite as hw
from tgsolver.handwrite import blocks, normalize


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
            self.assertNotIn("\\", box.s.replace("$", "").replace(r"\Rightarrow", "").replace(r"\dfrac", "")
                             .replace(r"\geq", "").replace("\\ ", ""), box.s)
            self.assertTrue(box.s.startswith("$") and not box.s.endswith("\\$"), box.s)


class BlocksTest(unittest.TestCase):
    def test_structure(self):
        md = ("# Sarlavha\n\n**Shart.** $x=1$ bo'lsin.\n\n---\n\n$$A=\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}$$\n\n"
              "<details>\n<summary>Tekshirish</summary>\n\n- birinchi\n- ikkinchi\n\n</details>\n\n"
              "<table bordered compact>\n<tr><th>x</th><td>1</td></tr>\n</table>\n\n"
              "![chizma](tg://photo?id=f1)\n\n## Javob\n\n$x=1$")
        kinds = [k for k, _ in blocks(md)]
        self.assertEqual(kinds, ["head1", "para", "display", "head3", "para", "para", "table", "image", "head2", "para"])
        self.assertNotIn("---", [p for k, p in blocks(md) if k == "para"])     # a rule is not text

    def test_matrices_are_split_out_of_a_formula(self):
        hw._setup()
        page = hw.Page()
        self.addCleanup(hw.plt.close, page.fig)
        boxes = hw.math_boxes(page, r"\Delta=\begin{vmatrix}1&2\\3&4\end{vmatrix}=-2", 15)
        self.assertEqual([type(b).__name__ for b in boxes], ["Text", "Matrix", "Text"])
        self.assertEqual(len(boxes[1].cells), 2)


class RenderTest(unittest.TestCase):
    def test_a_long_reply_flows_onto_more_pages(self):
        md = "# Uzun\n\n" + "\n\n".join(f"$$x_{{{i}}}=\\dfrac{{{i}}}{{2}}$$" for i in range(40)) + "\n\n## Javob\n\n$x=1$"
        with tempfile.TemporaryDirectory() as d:
            before = len(hw.FALLBACKS)
            pages = hw.render(md, Path(d) / "r", date="04.11.2026")
            self.assertGreater(len(pages), 1)
            self.assertTrue(all(p.exists() and p.stat().st_size > 20000 for p in pages))
            self.assertEqual(len(hw.FALLBACKS), before)


class PunctuationTest(unittest.TestCase):
    def test_a_lone_colon_never_starts_a_line(self):
        hw._setup()
        with tempfile.TemporaryDirectory() as d:
            w = hw.Writer(Path(d) / "r")
            drawn = []
            boxes = [hw.Text(w.page, "uzunso'z" * 6, hw.TEXT) for _ in range(2)] + [hw.Text(w.page, ":", hw.TEXT)]
            for b in boxes:
                b.draw = lambda page, x, cy, rnd, b=b: drawn.append((b.s, cy))
            w.line(boxes)
            self.assertEqual(drawn[-1][1], drawn[-2][1])       # the same line as the word before it
            self.assertNotEqual(drawn[0][1], drawn[1][1])      # the long words did wrap
            hw.plt.close(w.page.fig)


if __name__ == "__main__":
    unittest.main()
