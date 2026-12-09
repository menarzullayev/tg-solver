"""The full statement, several drawings, and open points (decisions of 2026-10-15)."""

import tempfile
import unittest
from pathlib import Path

from tgsolver.modules.checks.domain.lint import (
    FIGURE_REF,
    figure_ref,
    lint,
    lint_reply,
    place_figure,
    place_figures,
)
from tgsolver.modules.drawing.infrastructure import figure, graph
from tgsolver.modules.telegram.presentation.figures import figures_of, figures_text
from tgsolver.service import Service

MSG = "# 1-misol\n\n**Shart.** $x^2=4$ tenglamani yeching.\n\n## Yechim\n\n$$x=\\pm2$$"
TWO = "# T\n\n**Shart.** ikki masala\n\n## 5\n\n{{figure 1}}\n\nyechim 5\n\n## 6\n\n{{figure 2}}\n\nyechim 6"


class StatementTest(unittest.TestCase):
    def test_reply_needs_the_statement_near_the_top(self):
        self.assertEqual(lint_reply(MSG), [])
        self.assertIn("no **Shart.** section", " ".join(lint_reply(MSG.replace("**Shart.** ", ""))))
        late = "# T\n\na\n\nb\n\nc\n\nd\n\n**Shart.** kech"
        self.assertTrue(lint_reply(late))  # too far down to count
        self.assertEqual(lint(MSG.replace("**Shart.** ", "")), [])  # plain lint does not demand it

    def test_escaped_dollars_are_not_read_as_formulas(self):
        self.assertEqual(lint("narx \\$5 dan \\$" + "9" * 60 + " gacha"), [])
        self.assertTrue(lint("$" + "9" * 60 + "$"))


class PlacementTest(unittest.TestCase):
    def test_each_mark_becomes_its_own_picture(self):
        out = place_figures(TWO, {1: "5-masala", 2: "6-masala"})
        self.assertLess(out.index(figure_ref(1)), out.index("yechim 5"))
        self.assertLess(out.index("yechim 5"), out.index(figure_ref(2)))
        self.assertNotIn("{{figure", out)

    def test_missing_picture_drops_its_mark_and_unmarked_ones_follow_the_statement(self):
        out = place_figures(TWO, {2: "6"})
        self.assertNotIn(figure_ref(1), out)
        self.assertIn(figure_ref(2), out)
        self.assertNotIn("{{figure", out)
        blocks = place_figures("# T\n\n**Shart.** x\n\n## Y\n\ny", {1: "a", 2: "b"}).split("\n\n")
        self.assertEqual(blocks[2:4], [f"![a]({figure_ref(1)})", f"![b]({figure_ref(2)})"])

    def test_caption_keeps_parentheses_but_cannot_break_the_link(self):
        out = place_figures("# T\n\n**Shart.** x\n\n{{figure 1}}", {1: "5 (i): limit 2"})
        self.assertIn("![5 (i): limit 2](" + figure_ref(1) + ")", out)
        evil = place_figures("# T\n\n**Shart.** x\n\n{{figure 1}}", {1: "a](http://evil) ![b"})
        self.assertEqual(evil.count("]("), 1)
        self.assertNotIn("](http://evil", evil)

    def test_old_single_mark_still_means_figure_one(self):
        self.assertIn(FIGURE_REF, place_figure("# T\n\n**Shart.** x\n\n{{figure}}\n\ny", True, "c"))


class FakeTg:
    def __init__(self):
        self.calls = []

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        return {"sent": True, "photos": len(args.get("photos", []))}

    def close(self):
        pass


class SendTest(unittest.TestCase):
    def service(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        svc = Service({"data_dir": self.dir.name, "mcp_server": "x", "drafts_chat": "me"})
        self.addCleanup(svc.store.db.close)
        svc.tg = FakeTg()
        return svc

    def test_figures_are_renumbered_per_message_part(self):
        svc = self.service()
        svc.send(
            "grp",
            place_figures(TWO, {1: "a", 2: "b"}),
            photos={1: Path("one.png"), 2: Path("two.png")},
        )
        ((_, args),) = svc.tg.calls
        self.assertEqual(args["photos"], ["one.png", "two.png"])
        self.assertIn("tg://photo?id=p1", args["text"])
        self.assertIn("tg://photo?id=p2", args["text"])
        self.assertNotIn("id=f", args["text"])

    def test_second_part_numbers_its_own_pictures_from_one(self):
        svc = self.service()
        filler = "\n\n".join(["p" * 900] * 25)
        text = place_figures(
            "# T\n\n**Shart.** x\n\n{{figure 1}}\n\n" + filler + "\n\n{{figure 2}}\n\nend",
            {1: "a", 2: "b"},
        )
        svc.send("grp", text, photos={1: Path("one.png"), 2: Path("two.png")})
        self.assertEqual([a["photos"] for _, a in svc.tg.calls], [["one.png"], ["two.png"]])
        self.assertIn("tg://photo?id=p1", svc.tg.calls[1][1]["text"])

    def test_a_picture_without_a_file_is_removed_not_sent_broken(self):
        svc = self.service()
        text = place_figures(
            "# T\n\n**Shart.** x\n\n{{figure 1}}\n\n{{figure 2}}\n\ny", {1: "a", 2: "b"}
        )
        svc.send("grp", text, photos={1: Path("one.png")})
        ((_, args),) = svc.tg.calls
        self.assertEqual(args["photos"], ["one.png"])
        self.assertNotIn("tg://photo?id=f", args["text"])

    def test_stored_figures_round_trip(self):
        self.assertEqual(
            figures_of(figures_text({2: "b.png", 1: "a.png"})), {1: "a.png", 2: "b.png"}
        )
        self.assertEqual(
            figures_of("old.png"), {1: "old.png"}
        )  # stored before there could be several
        self.assertEqual(figures_of(None), {})
        self.assertIsNone(figures_text({}))


class BigMatrixTest(unittest.TestCase):
    ROWS = ([2, 1, 0, -1, 3], [1, 0, 2, 1, 1], [0, 3, 1, 2, -2], [1, 1, 0, 1, 1], [3, -1, 2, 0, 1])

    def test_five_by_five_fits_as_a_compact_table(self):
        body = "\n".join(
            "<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in self.ROWS
        )
        self.assertEqual(lint("$\\Delta=$\n\n<table bordered compact>\n" + body + "\n</table>"), [])

    def test_five_by_five_as_a_formula_is_still_refused(self):
        row = "&".join(["1"] * 5)
        formula = "$$\\begin{vmatrix}" + row + "\\\\" + row + "\\end{vmatrix}$$"
        self.assertIn("matrix wider than 4 columns", " ".join(lint(formula)))


def graph_spec(marks):
    return {
        "needed": True,
        "title": "",
        "points": [],
        "segments": [],
        "circles": [],
        "faces": [],
        "surfaces": [],
        "angles": [],
        "source_image": 0,
        "source_points": [],
        "graph": {
            "functions": [
                {"expr": "sin(x)/x", "label": "y", "x_min": 0, "x_max": 0, "dashed": False}
            ],
            "curves": [],
            "x_min": -3,
            "x_max": 3,
            "y_min": 0,
            "y_max": 0,
            "equal": False,
            "marks": marks,
            "lines": [],
            "fills": [],
        },
    }


class OpenMarkTest(unittest.TestCase):
    def test_open_mark_is_drawn_hollow_and_others_filled(self):
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        spec = graph_spec(
            [
                {"x": 0, "y": 1, "label": "(0; 1)", "open": True},
                {"x": 3.1416, "y": 0, "label": "(π; 0)", "open": False},
            ]
        )
        captured = {}
        real = plt.Figure.savefig

        def keep(fig, *a, **k):
            captured["fig"] = fig
            return real(fig, *a, **k)

        plt.Figure.savefig = keep
        try:
            with tempfile.TemporaryDirectory() as d:
                figure.render(spec, Path(d) / "o.png")
        finally:
            plt.Figure.savefig = real
        dots = {
            round(float(l.get_xdata()[0]), 2): l.get_markerfacecolor()
            for l in captured["fig"].axes[0].lines
            if l.get_marker() == "o" and len(l.get_xdata()) == 1
        }
        self.assertEqual(dots[0.0], "white")
        self.assertNotEqual(dots[3.14], "white")

    def test_open_must_be_true_or_false(self):
        with self.assertRaises(graph.GraphError):
            graph.validate(graph_spec([{"x": 0, "y": 0, "label": "", "open": "ha"}])["graph"])


if __name__ == "__main__":
    unittest.main()
