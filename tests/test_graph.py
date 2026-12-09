import math
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from tgsolver.modules.drawing.infrastructure import figure, graph


def graph_spec(**over):
    g = {
        "functions": [
            {
                "expr": "x**2 - 4*x + 3",
                "label": "y = x² − 4x + 3",
                "x_min": 0,
                "x_max": 0,
                "dashed": False,
            }
        ],
        "x_min": -1,
        "x_max": 5,
        "y_min": 0,
        "y_max": 0,
        "equal": False,
        "marks": [
            {"x": 1, "y": 0, "label": "(1; 0)"},
            {"x": 3, "y": 0, "label": "(3; 0)"},
            {"x": 2, "y": -1, "label": "(2; −1)"},
        ],
        "lines": [{"axis": "x", "value": 2, "label": "x = 2"}],
        "fills": [{"function": 0, "x_from": 1, "x_to": 3}],
    }
    g.update(over)
    return {
        "needed": True,
        "title": "Parabola",
        "points": [],
        "segments": [],
        "circles": [],
        "faces": [],
        "surfaces": [],
        "angles": [],
        "graph": g,
        "source_image": 0,
        "source_points": [],
    }


def triangle_spec():
    pts = {"A": (0, 0, 0), "B": (4, 0, 0), "C": (0, 3, 0)}
    return {
        "needed": True,
        "title": "",
        "source_image": 0,
        "source_points": [],
        "points": [
            {"name": n, "x": x, "y": y, "z": z, "show": True} for n, (x, y, z) in pts.items()
        ],
        "segments": [{"a": a, "b": b, "dashed": False, "label": ""} for a, b in ("AB", "BC", "CA")],
        "circles": [],
        "faces": [],
        "surfaces": [],
        "angles": [
            {"at": "A", "from": "B", "to": "C", "label": "", "right": True},
            {"at": "B", "from": "A", "to": "C", "label": "β", "right": False},
        ],
    }


class ExpressionTest(unittest.TestCase):
    def test_evaluates_ordinary_formulas(self):
        x = np.array([0.0, 1.0, 2.0])
        self.assertTrue(np.allclose(graph.compile_expr("x**2 - 4*x + 3")(x), [3, 0, -1]))
        self.assertTrue(np.allclose(graph.compile_expr("x^2")(x), [0, 1, 4]))
        self.assertTrue(np.allclose(graph.compile_expr("2*sin(pi*x/2) + e**0")(x), [1, 3, 1]))
        self.assertTrue(np.allclose(graph.compile_expr("-abs(x - 1)")(x), [-1, 0, -1]))
        self.assertTrue(np.allclose(graph.compile_expr("5")(x), [5, 5, 5]))  # constants broadcast

    def test_refuses_anything_that_is_not_arithmetic(self):
        for bad in (
            "__import__('os').system('calc')",
            "open('x')",
            "x.real",
            "x[0]",
            "lambda: 1",
            "y + 1",
            "exec('1')",
            "(x for x in [1])",
            "sin",
            "sin(x, 2)",
            "sin(x=1)",
            "x if x else 1",
            "'a' * 5",
            "x; x",
            "",
            "x" * 200,
            "max(x, 1)",
            "getattr(x, 'real')",
            "1 < x",
        ):
            with self.subTest(bad=bad), self.assertRaises(graph.GraphError):
                graph.compile_expr(bad)

    def test_huge_powers_do_not_hang_or_crash(self):
        start = time.time()
        y = graph.compile_expr("9**9**9 + x")(np.array([1.0]))
        self.assertLess(time.time() - start, 1.0)
        self.assertFalse(np.isfinite(y).any())

    def test_poles_and_domain_gaps_become_breaks(self):
        _, y = graph.sample(graph.compile_expr("1/x"), -2, 2, y_span=10)
        self.assertTrue(np.isnan(y).any())  # the curve is cut at x = 0
        self.assertLess(np.nanmax(np.abs(np.diff(y))), 20)  # no near-vertical joining stroke
        _, y = graph.sample(graph.compile_expr("sqrt(x)"), -1, 1, y_span=2)
        self.assertTrue(np.isnan(y[0]) and np.isfinite(y[-1]))

    def test_a_removable_singularity_draws_no_stroke_to_the_axis(self):
        # Milliy_Sertifikat_BMBA 1033284: rounding made the sample at x ~ 1e-16 exactly 0
        for span in (7, None):
            _, y = graph.sample(
                graph.compile_expr("(1-cos(6*x))/(x*sin(3*x))"), -0.9, 0.9, y_span=span
            )
            self.assertGreater(np.nanmin(y), 0.5)
            self.assertLess(np.isnan(y).sum(), 3)  # only the hole itself is cut
        _, y = graph.sample(graph.compile_expr("sin(x)"), -3, 3, y_span=2)
        self.assertFalse(np.isnan(y).any())  # a smooth curve keeps every sample


def two_curves_spec():
    """Region between y = x and y = x² on [0, 1]; its area is 1/6."""
    fn = lambda expr, label: {"expr": expr, "label": label, "x_min": 0, "x_max": 0, "dashed": False}
    return graph_spec(
        functions=[fn("x", "y = x"), fn("x**2", "y = x²")],
        x_min=-0.5,
        x_max=1.5,
        marks=[{"x": 0, "y": 0, "label": "(0; 0)"}, {"x": 1, "y": 1, "label": "(1; 1)"}],
        lines=[],
        fills=[{"function": 0, "to_function": 1, "x_from": 0, "x_to": 1}],
    )


class FillTest(unittest.TestCase):
    def test_region_between_two_curves_has_the_right_area(self):
        g = two_curves_spec()["graph"]
        fns = graph.validate(g)
        x, y, base = graph.fill_region(fns, g["fills"][0], 0, 1, n=2001)
        self.assertAlmostEqual(float(np.trapezoid(y - base, x)), 1 / 6, places=5)
        self.assertTrue(np.all(y >= base - 1e-12))  # y = x stays above y = x² on [0, 1]

    def test_fill_to_axis_is_the_default_and_minus_one(self):
        g = graph_spec()["graph"]  # this fill has no to_function key
        fns = graph.validate(g)
        for fill in (g["fills"][0], {**g["fills"][0], "to_function": -1}):
            x, y, base = graph.fill_region(fns, fill, 1, 3, n=2001)
            self.assertTrue(np.all(base == 0))
            self.assertAlmostEqual(float(np.trapezoid(y - base, x)), -4 / 3, places=5)

    def test_rejects_bad_second_function(self):
        for other in (0, 5, -2, 1.0, True, "1"):  # itself, missing, below -1, wrong types
            spec = two_curves_spec()
            spec["graph"]["fills"][0]["to_function"] = other
            with self.subTest(other=other), self.assertRaises(graph.GraphError):
                graph.validate(spec["graph"])

    def test_renders_two_curve_fill(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "f.png"
            self.assertEqual(figure.render(two_curves_spec(), out), "graph")
            self.assertGreater(out.stat().st_size, 10_000)


def vectors_spec():
    """a = (3; 2), b = (1; 4) and their sum on a bare coordinate plane (no functions)."""
    pts = {"O": (0, 0), "A": (3, 2), "B": (1, 4), "C": (4, 6)}
    seg = lambda a, b, label, dashed=False, arrow=True: {
        "a": a,
        "b": b,
        "dashed": dashed,
        "arrow": arrow,
        "label": label,
    }
    spec = graph_spec(
        functions=[], x_min=-1, x_max=6, y_min=-1, y_max=7, marks=[], lines=[], fills=[]
    )
    spec["points"] = [
        {"name": n, "x": x, "y": y, "z": 0, "show": True} for n, (x, y) in pts.items()
    ]
    spec["segments"] = [
        seg("O", "A", "a"),
        seg("O", "B", "b"),
        seg("O", "C", "a + b"),
        seg("A", "C", "", dashed=True, arrow=False),
        seg("B", "C", "", dashed=True, arrow=False),
    ]
    return spec


class VectorTest(unittest.TestCase):
    def arrows(self, seg):
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots()
        graph.draw_segment(ax, (0, 0), (3, 2), seg)
        found = [t.arrow_patch for t in ax.texts if t.arrow_patch is not None]
        limits = (ax.get_xlim(), ax.get_ylim())
        plt.close(fig)
        return found, limits

    def test_arrow_flag_draws_exactly_one_head_and_plain_segments_none(self):
        found, limits = self.arrows({"dashed": False, "arrow": True, "label": ""})
        self.assertEqual(len(found), 1)
        self.assertTrue(limits[0][1] >= 3 and limits[1][1] >= 2)  # the vector is inside the view
        self.assertEqual(self.arrows({"dashed": False, "arrow": False, "label": ""})[0], [])
        self.assertEqual(self.arrows({"dashed": True, "label": ""})[0], [])  # key missing: no arrow

    def test_label_stays_on_its_own_side_of_the_line(self):
        self.assertEqual(
            graph.label_anchor((-1, 0)), ("right", "center")
        )  # left of a vertical vector
        self.assertEqual(graph.label_anchor((1, 0)), ("left", "center"))
        self.assertEqual(graph.label_anchor((0, -1)), ("center", "top"))  # below a horizontal one
        self.assertEqual(graph.label_anchor((-0.6, 0.8)), ("right", "bottom"))

    def test_vectors_on_bare_axes_render_as_graph(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "v.png"
            self.assertEqual(figure.render(vectors_spec(), out), "graph")
            self.assertGreater(out.stat().st_size, 10_000)

    def test_no_functions_and_no_range_is_not_a_graph(self):
        spec = vectors_spec()
        spec["graph"].update(x_min=0, x_max=0)
        self.assertFalse(figure.is_graph(spec))
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(
                figure.render(spec, Path(d) / "v.png"), "2d"
            )  # falls back to a plain drawing

    def test_empty_plane_with_automatic_range_is_refused(self):
        spec = graph_spec(
            functions=[], marks=[], lines=[], fills=[]
        )  # y range 0..0, nothing to show
        with tempfile.TemporaryDirectory() as d, self.assertRaises(figure.FigureError):
            figure.render(spec, Path(d) / "v.png")

    def test_vector_in_solid_geometry_renders(self):
        spec = vectors_spec()
        spec["graph"].update(x_min=0, x_max=0)
        spec["points"][3]["z"] = 5  # lift C out of the plane
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(figure.render(spec, Path(d) / "v.png"), "auto")


def curve(kind, label="", x="", y="", r="", t0=0.0, t1=2 * math.pi, fill=False):
    return {
        "kind": kind,
        "x_expr": x,
        "y_expr": y,
        "r_expr": r,
        "t_min": t0,
        "t_max": t1,
        "label": label,
        "dashed": False,
        "fill": fill,
    }


def curves_spec(*curves, **over):
    base = dict(
        functions=[],
        curves=list(curves),
        x_min=0,
        x_max=0,
        y_min=0,
        y_max=0,
        marks=[],
        lines=[],
        fills=[],
    )
    base.update(over)
    return graph_spec(**base)


class CurveTest(unittest.TestCase):
    def points(self, c):
        ((spec, fn),) = graph.compile_curves({"curves": [c]})
        return graph.sample_curve(spec, fn)

    def test_parametric_circle_has_constant_radius(self):
        x, y = self.points(curve("parametric", x="2*cos(t)", y="2*sin(t)"))
        self.assertTrue(np.allclose(np.hypot(x, y), 2))
        self.assertAlmostEqual(x[0], 2)
        self.assertAlmostEqual(y[len(y) // 4], 2, places=6)

    def test_polar_cardioid_passes_through_known_points(self):
        x, y = self.points(curve("polar", r="1 + cos(t)"))
        self.assertTrue(np.allclose([x[0], y[0]], [2, 0]))  # t = 0
        self.assertTrue(
            np.allclose([x[len(x) // 2], y[len(y) // 2]], [0, 0], atol=1e-9)
        )  # t = π: the cusp
        self.assertTrue(np.allclose([x[len(x) // 4], y[len(y) // 4]], [0, 1], atol=1e-9))  # t = π/2
        area = 0.5 * abs(float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1])))  # shoelace formula
        self.assertAlmostEqual(area, 1.5 * math.pi, places=3)  # known area 3π/2

    def test_curve_uses_t_and_function_uses_x(self):
        with self.assertRaises(graph.GraphError):
            graph.compile_curves({"curves": [curve("parametric", x="cos(x)", y="sin(x)")]})
        with self.assertRaises(graph.GraphError):
            graph.compile_expr("t**2")
        self.assertTrue(np.allclose(graph.compile_expr("t**2", "t")(np.array([3.0])), [9]))

    def test_rejects_bad_curves(self):
        bad = [
            curve("spiral", r="t"),
            curve("polar", r="t", t0=3, t1=1),
            curve("polar", r=""),
            curve("parametric", x="cos(t)", y=""),
            curve("polar", r="__import__('os')"),
            curve("polar", r="sqrt(-1 - t**2)"),
        ]
        with tempfile.TemporaryDirectory() as d:
            for c in bad:
                with self.subTest(c=c), self.assertRaises(figure.FigureError):
                    figure.render(curves_spec(c), Path(d) / "c.png")

    def test_branch_jumps_are_cut(self):
        x, y = self.points(curve("parametric", x="t", y="tan(t)", t0=-4, t1=4))
        self.assertTrue(np.isnan(y).any())
        ok = np.isfinite(y[1:]) & np.isfinite(y[:-1])
        self.assertLess(np.abs(np.diff(y))[ok].max(), 20)  # no stroke across a pole

    def test_curves_size_the_picture_and_functions_still_need_a_range(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "c.png"
            spec = curves_spec(
                curve("polar", "r = 1 + cos φ", r="1 + cos(t)", fill=True),
                curve("parametric", "x² + y² = 4", x="2*cos(t)", y="2*sin(t)"),
            )
            self.assertTrue(figure.is_graph(spec))
            self.assertEqual(figure.render(spec, out), "graph")
            self.assertGreater(out.stat().st_size, 10_000)
            fn = {"expr": "x", "label": "", "x_min": 0, "x_max": 0, "dashed": False}
            with self.assertRaises(figure.FigureError):  # a function, but no x-range
                figure.render(curves_spec(curve("polar", r="1"), functions=[fn]), out)


class OpenMarkTest(unittest.TestCase):
    def test_open_mark_is_drawn_hollow_and_others_filled(self):
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        spec = graph_spec(
            marks=[
                {"x": 0, "y": 2, "label": "(0; 2)", "open": True},
                {"x": 1, "y": 0, "label": "(1; 0)", "open": False},
            ]
        )
        captured = {}
        real_savefig = plt.Figure.savefig

        def keep(fig, *a, **k):
            captured["fig"] = fig
            return real_savefig(fig, *a, **k)

        with tempfile.TemporaryDirectory() as d:
            plt.Figure.savefig = keep
            try:
                figure.render(spec, Path(d) / "o.png")
            finally:
                plt.Figure.savefig = real_savefig
        dots = {
            (round(l.get_xdata()[0], 3), round(l.get_ydata()[0], 3)): l.get_markerfacecolor()
            for l in captured["fig"].axes[0].lines
            if l.get_marker() == "o" and len(l.get_xdata()) == 1
        }
        self.assertEqual(dots[(0, 2)], "white")
        self.assertNotEqual(dots[(1, 0)], "white")

    def test_open_must_be_a_boolean(self):
        with self.assertRaises(graph.GraphError):
            graph.validate(graph_spec(marks=[{"x": 0, "y": 0, "label": "", "open": "ha"}])["graph"])


class GraphRenderTest(unittest.TestCase):
    def test_renders_png(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "g.png"
            self.assertEqual(figure.render(graph_spec(), out), "graph")
            self.assertGreater(out.stat().st_size, 10_000)

    def test_rejects_bad_graphs(self):
        bad_specs = [
            graph_spec(x_min=5, x_max=-1),
            graph_spec(
                functions=[
                    {"expr": "import os", "label": "", "x_min": 0, "x_max": 0, "dashed": False}
                ]
            ),
            graph_spec(fills=[{"function": 3, "x_from": 0, "x_to": 1}]),
            graph_spec(lines=[{"axis": "z", "value": 1, "label": ""}]),
            graph_spec(marks=[{"x": float("inf"), "y": 0, "label": ""}]),
            graph_spec(
                functions=[
                    {
                        "expr": "sqrt(-1 - x**2)",
                        "label": "",
                        "x_min": 0,
                        "x_max": 0,
                        "dashed": False,
                    }
                ]
            ),
        ]
        with tempfile.TemporaryDirectory() as d:
            for spec in bad_specs:
                with self.subTest(spec=spec["graph"]), self.assertRaises(figure.FigureError):
                    figure.render(spec, Path(d) / "g.png")


class AngleTest(unittest.TestCase):
    def test_arc_lies_between_the_sides_at_fixed_radius(self):
        spec = triangle_spec()
        P = figure.validate(spec)
        arc, label = figure.angle_mark(P, spec["angles"][1], 0.5)  # angle at B
        self.assertTrue(np.allclose(np.linalg.norm(arc - P["B"], axis=1), 0.5))
        to_a, to_c = figure._unit(P["A"] - P["B"]), figure._unit(P["C"] - P["B"])
        self.assertTrue(np.allclose(figure._unit(arc[0] - P["B"]), to_a))
        self.assertTrue(np.allclose(figure._unit(arc[-1] - P["B"]), to_c))
        self.assertAlmostEqual(
            math.degrees(math.acos(to_a @ to_c)), math.degrees(math.atan(3 / 4)), places=6
        )

    def test_right_angle_is_a_square_corner(self):
        spec = triangle_spec()
        P = figure.validate(spec)
        sq, _ = figure.angle_mark(P, spec["angles"][0], 0.5)
        self.assertTrue(np.allclose(sq, [[0.3, 0, 0], [0.3, 0.3, 0], [0, 0.3, 0]]))

    def test_rejects_bad_angles(self):
        for bad in (
            {"at": "A", "from": "B", "to": "Z", "label": "", "right": False},
            {"at": "A", "from": "A", "to": "B", "label": "", "right": False},
            {"at": "A", "from": "B", "to": "C", "label": "far too long label", "right": False},
        ):
            spec = triangle_spec()
            spec["angles"] = [bad]
            with self.subTest(bad=bad), self.assertRaises(figure.FigureError):
                figure.validate(spec)

    def test_renders_triangle_with_angles(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "t.png"
            self.assertEqual(figure.render(triangle_spec(), out), "2d")
            self.assertGreater(out.stat().st_size, 5_000)


if __name__ == "__main__":
    unittest.main()
