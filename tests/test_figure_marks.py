"""Angle arcs, arrowheads and balls in drawings (2026-11-09): an arc seen edge-on became a loop beside
its rays (oliy_matematika_tv 2745856), arrowheads at one point covered it (2746074), and a ball drawn
as a great circle became a tilted ellipse (IDC_chat 165565)."""

import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import matplotlib

matplotlib.use("Agg")
from matplotlib.axes import Axes

from tgsolver.modules.drawing.infrastructure import figure, graph
from tests.test_labels import pt, seg, spec


class ArcTest(unittest.TestCase):
    def test_the_arc_lies_between_the_drawn_rays(self):
        o, a, b = np.array([0.0, 0]), np.array([10.0, 0]), np.array([-6.0, 8])  # 126.87° apart
        outline, label = figure.arc_on_page(o, a, b, 1.0)
        angles = [math.degrees(math.atan2(y, x)) for x, y in outline - o]
        self.assertAlmostEqual(angles[0], 0, places=6)
        self.assertAlmostEqual(angles[-1], 126.87, places=1)
        self.assertTrue(all(-1e-9 <= t <= 126.88 for t in angles))
        self.assertTrue(np.allclose(np.linalg.norm(outline - o, axis=1), 1.0))
        self.assertAlmostEqual(math.degrees(math.atan2(label[1], label[0])), 63.43, places=1)

    def test_it_takes_the_smaller_way_round(self):
        o, a, b = np.array([0.0, 0]), np.array([1.0, -0.2]), np.array([1.0, 0.2])
        outline, _ = figure.arc_on_page(o, a, b, 0.2)
        self.assertTrue(all(x > 0 for x, _ in outline))  # not the 337° way through the back

    def test_an_angle_whose_plane_is_seen_edge_on_still_draws_between_the_rays(self):
        # the 2745856 vectors: the 3D arc projected to a loop off the rays
        s = spec(
            [pt("O", 0, 0, 0), pt("P", 1, 13, -13), pt("Q", -6, -10, 6)],
            [dict(seg("O", "P"), arrow=True), dict(seg("O", "Q"), arrow=True)],
            [{"at": "O", "from": "P", "to": "Q", "right": False, "label": "φ"}],
        )
        with (
            mock.patch.object(figure, "arc_on_page", wraps=figure.arc_on_page) as arc,
            tempfile.TemporaryDirectory() as d,
        ):
            figure.render(s, Path(d) / "f.png")
        self.assertEqual(arc.call_count, 1)


class ArrowheadTest(unittest.TestCase):
    def draw(self, segments):
        s = spec([pt("A", 0, 0), pt("B", 4, 0), pt("C", 2, 3), pt("D", 2, -3)], segments)
        seen = []
        real = graph.draw_segment
        with (
            mock.patch.object(
                graph,
                "draw_segment",
                side_effect=lambda ax, a, b, sg, *r, **k: (
                    seen.append(sg) or real(ax, a, b, sg, *r, **k)
                ),
            ),
            tempfile.TemporaryDirectory() as d,
        ):
            figure.render(s, Path(d) / "f.png")
        return {(sg["a"], sg["b"]): sg.get("shrink", 0) for sg in seen}

    def test_heads_meeting_at_one_point_stop_short_of_it(self):
        got = self.draw(
            [
                dict(seg("A", "D"), arrow=True),
                dict(seg("C", "D"), arrow=True),
                dict(seg("B", "D"), arrow=True),
                dict(seg("A", "B"), arrow=True),
            ]
        )
        self.assertEqual([got[("A", "D")], got[("C", "D")], got[("B", "D")]], [4, 4, 4])
        self.assertEqual(got[("A", "B")], 0)  # a single head still touches its point


class BallTest(unittest.TestCase):
    def test_a_ball_is_round_on_the_page_in_any_view(self):
        s = spec([pt("O", 0, 0, 0), pt("S", 0, 0, 8), pt("I", 0, 0, 3)], [seg("O", "S")])
        s["circles"] = [
            {"center": "I", "radius": 3, "normal": [0, 1, 0], "dashed": False, "sphere": True}
        ]
        lines = []
        real = Axes.plot
        with (
            mock.patch.object(
                Axes,
                "plot",
                autospec=True,
                side_effect=lambda self, *a, **k: lines.append(a) or real(self, *a, **k),
            ),
            tempfile.TemporaryDirectory() as d,
        ):
            figure.render(s, Path(d) / "f.png")
        outlines = [np.c_[a[0], a[1]] for a in lines if len(a) >= 2 and np.size(a[0]) == 181]
        self.assertTrue(outlines)
        ring = outlines[0]
        centre = (
            ring.max(axis=0) + ring.min(axis=0)
        ) / 2  # the closed ring repeats its first point
        radii = np.linalg.norm(ring - centre, axis=1)
        self.assertLess(radii.max() - radii.min(), 1e-6)  # a circle, not a tilted ellipse
        self.assertAlmostEqual(radii.mean(), 3.0, places=6)

    def test_the_prompt_asks_for_balls(self):
        text = (Path(__file__).resolve().parent.parent / "prompts" / "figure.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("`sphere` true draws a ball", text)
        self.assertIn("sphere", figure.FIGURE_SCHEMA["properties"]["circles"]["items"]["required"])


class SituationFirstTest(unittest.TestCase):
    """Owner, 2026-12-08: the first drawing shows the situation; a chain of steps only comes on top of it."""

    def test_the_prompt_asks_for_the_situation_first(self):
        text = (Path(__file__).resolve().parent.parent / "prompts" / "figure.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("The FIRST drawing of every problem shows the situation itself", text)
        self.assertNotIn("ALWAYS a scheme of kind", text)

    def test_a_chain_only_answer_is_counted(self):
        from tgsolver.service import chain_only

        self.assertTrue(chain_only({"needed": True, "scheme": {"kind": "chain", "rows": []}}))
        # NEGATIVE: a tree, a shape or a graph is a situation drawing
        self.assertFalse(chain_only({"needed": True, "scheme": {"kind": "tree"}}))
        self.assertFalse(
            chain_only({"needed": True, "scheme": {"kind": ""}, "segments": [{"a": "A", "b": "B"}]})
        )


if __name__ == "__main__":
    unittest.main()
