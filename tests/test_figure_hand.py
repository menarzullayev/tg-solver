"""DECISION-009: figures of the notebook pages are sketched in pencil on a transparent picture."""

import tempfile
import unittest
import unittest.mock
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

from tgsolver import labels
from tgsolver.modules.drawing.domain import figure
from tgsolver.service import Service

TRIANGLE = dict(
    title="",
    circles=[],
    faces=[["A", "B", "C"]],
    surfaces=[],
    points=[
        dict(name="A", x=0, y=8, z=0, show=True),
        dict(name="B", x=-6, y=0, z=0, show=True),
        dict(name="C", x=6, y=0, z=0, show=True),
        dict(name="H", x=0, y=0, z=0, show=True),
    ],
    segments=[
        dict(a="A", b="B", dashed=False, arrow=False, label="10"),
        dict(a="A", b="C", dashed=False, arrow=False, label="10"),
        dict(a="B", b="C", dashed=False, arrow=False, label="12"),
        dict(a="A", b="H", dashed=True, arrow=False, label="8"),
    ],
    angles=[dict(at="H", **{"from": "A"}, to="B", label="", right=True)],
)
PARABOLA = dict(
    points=[],
    segments=[],
    circles=[],
    faces=[],
    surfaces=[],
    angles=[],
    title="",
    graph=dict(
        x_min=-3,
        x_max=3,
        y_min=-1,
        y_max=10,
        functions=[dict(expr="x**2", label="y = x²", x_min=0, x_max=0)],
        curves=[],
        lines=[],
        marks=[],
        fills=[],
    ),
)


def pixels(path):
    return np.array(Image.open(path).convert("RGBA"))


class HandFigureTest(unittest.TestCase):
    def test_hand_figure_is_transparent_and_in_pencil_colours(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.png"
            figure.render_hand(TRIANGLE, path)
            a = pixels(path)
            self.assertEqual(a[2, 2, 3], 0)  # the corner is paper, not white
            solid = a[a[..., 3] > 200][:, :3].astype(int)
            ink = np.array([int(figure.HAND_INK["ink"][i : i + 2], 16) for i in (1, 3, 5)])
            clean_ink = np.array([int(figure.INK[i : i + 2], 16) for i in (1, 3, 5)])
            self.assertGreater((np.abs(solid - ink).sum(1) < 40).sum(), 200)  # lines in graphite
            self.assertEqual(
                (np.abs(solid - clean_ink).sum(1) < 40).sum(), 0
            )  # none of the clean navy left

    def test_clean_figure_is_still_white_and_opaque(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.png"
            figure.render(TRIANGLE, path)
            a = pixels(path)
            self.assertEqual(tuple(a[2, 2]), (255, 255, 255, 255))

    def test_sketch_is_on_only_while_drawing(self):
        seen = []
        real = figure.render

        def spy(spec, out, size=None):
            seen.append((plt.rcParams["path.sketch"], labels.PAPER))
            return real(spec, out, size)

        before = plt.rcParams["path.sketch"]
        with (
            tempfile.TemporaryDirectory() as tmp,
            unittest.mock.patch.object(figure, "render", spy),
        ):
            figure.render_hand(TRIANGLE, Path(tmp) / "s.png")
        self.assertEqual(seen, [(figure.HAND_SKETCH, "none")])
        self.assertEqual(plt.rcParams["path.sketch"], before)
        self.assertEqual(labels.PAPER, "white")

    def test_paper_is_restored_after_an_error(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            unittest.mock.patch.object(figure, "render", side_effect=RuntimeError("boom")),
        ):
            with self.assertRaises(RuntimeError):
                figure.render_hand(TRIANGLE, Path(tmp) / "e.png")
        self.assertEqual(labels.PAPER, "white")
        self.assertIsNone(plt.rcParams["path.sketch"])

    def test_a_site_plan_is_not_sketched(self):
        calls = []
        with (
            tempfile.TemporaryDirectory() as tmp,
            unittest.mock.patch.object(figure.plan, "is_plan", return_value=True),
            unittest.mock.patch.object(
                figure,
                "render",
                lambda *a, **k: calls.append(plt.rcParams["path.sketch"]) or "plan",
            ),
        ):
            how = figure.render_hand({"plan": {}}, Path(tmp) / "p.png")
        self.assertEqual(how, "plan")
        self.assertEqual(calls, [None])  # drawn without the sketch setting

    def test_a_graph_is_drawn_by_hand_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "g.png"
            how = figure.render_hand(PARABOLA, path)
            self.assertEqual(how, "graph")
            self.assertEqual(pixels(path)[2, 2, 3], 0)

    def test_the_pages_get_the_pencil_version_when_there_is_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            clean, other = Path(tmp) / "a_1.png", Path(tmp) / "a_2.png"
            for p in (clean, other):
                p.write_bytes(b"x")
            (Path(tmp) / "a_1_hand.png").write_bytes(b"y")
            got = Service.page_figures({1: clean, 2: other})
            self.assertEqual(got[1].name, "a_1_hand.png")
            self.assertEqual(got[2], other)  # no pencil version: the clean one
        self.assertEqual(Service.page_figures(None), {})


if __name__ == "__main__":
    unittest.main()
