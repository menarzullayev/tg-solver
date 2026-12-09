import copy
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

from tgsolver.modules.drawing.infrastructure import figure

S3, S6 = math.sqrt(3), math.sqrt(6)


def tetra_spec():
    """Regular tetrahedron, edge 6, with the incircle of the base ACD."""
    pts = {
        "A": (0, 0, 0),
        "D": (6, 0, 0),
        "C": (3, 3 * S3, 0),
        "B": (3, S3, 2 * S6),
        "O": (3, S3, 0),
    }
    return {
        "needed": True,
        "title": "Tetraedr",
        "points": [
            {"name": n, "x": x, "y": y, "z": z, "show": True} for n, (x, y, z) in pts.items()
        ],
        "segments": [
            {"a": a, "b": b, "dashed": a + b == "AC", "label": ""}
            for a, b in ("AD", "DC", "AC", "AB", "DB", "CB")
        ],
        "circles": [{"center": "O", "radius": S3, "normal": [0, 0, 1], "dashed": False}],
        "faces": [["A", "C", "D"]],
        "surfaces": [],
        "source_image": 0,
        "source_points": [],
    }


def wedge_spec():
    """Tetrahedron with the incircles of ACD and BCD joined by a truncated cylinder."""
    spec = tetra_spec()
    spec["points"].append({"name": "O2", "x": 4, "y": 4 * S3 / 3, "z": 2 * S6 / 3, "show": True})
    n = np.cross(np.array([3, S3, 2 * S6]) - [6, 0, 0], np.array([3, 3 * S3, 0]) - [6, 0, 0])
    spec["circles"].append(
        {"center": "O2", "radius": S3, "normal": list(n / np.linalg.norm(n)), "dashed": False}
    )
    spec["surfaces"] = [{"from": "O", "to": "O2"}]
    return spec


class ValidateTest(unittest.TestCase):
    def test_good_spec_passes(self):
        self.assertEqual(set(figure.validate(tetra_spec())), set("ADCBO"))

    def bad(self, mutate):
        spec = tetra_spec()
        mutate(spec)
        with self.assertRaises(figure.FigureError):
            figure.validate(spec)

    def test_rejects_unknown_point_in_segment(self):
        self.bad(lambda s: s["segments"].append({"a": "A", "b": "Z", "dashed": False, "label": ""}))

    def test_rejects_non_finite_and_huge_numbers(self):
        self.bad(lambda s: s["points"][0].update(x=float("nan")))
        self.bad(lambda s: s["points"][0].update(x=1e9))
        self.bad(lambda s: s["points"][0].update(x="3"))

    def test_rejects_duplicate_names_and_bad_circles(self):
        self.bad(lambda s: s["points"].append(dict(s["points"][0])))
        self.bad(lambda s: s["circles"][0].update(radius=0))
        self.bad(lambda s: s["circles"][0].update(normal=[0, 0, 0]))
        self.bad(lambda s: s["circles"][0].update(center="Q"))

    def test_rejects_oversized_specs(self):
        self.bad(lambda s: s["segments"].extend(copy.deepcopy(s["segments"][:1]) * 100))
        self.bad(lambda s: s.update(points=s["points"][:1]))


class SurfaceTest(unittest.TestCase):
    def test_truncated_cylinder_generators_are_parallel_and_meet_on_cd(self):
        spec = wedge_spec()
        P = figure.validate(spec)
        a, b = figure.lateral_surface(spec, P, spec["surfaces"][0])
        gen = b - a
        length = np.linalg.norm(gen, axis=1)
        axis = (P["O2"] - P["O"]) / 2  # |O O2| = 2
        long_ones = length > 1e-6
        self.assertTrue(np.allclose(gen[long_ones] / length[long_ones, None], axis, atol=1e-9))
        self.assertAlmostEqual(length.min(), 0, places=6)  # the circles touch at the midpoint of CD
        self.assertAlmostEqual(length.max(), 4, places=3)

    def test_straight_cylinder_and_cone(self):
        spec = tetra_spec()
        spec["points"].append({"name": "T", "x": 3, "y": S3, "z": 5, "show": True})
        spec["circles"].append({"center": "T", "radius": S3, "normal": [0, 0, -1], "dashed": False})
        spec["surfaces"] = [{"from": "O", "to": "T"}]
        P = figure.validate(spec)
        a, b = figure.lateral_surface(spec, P, spec["surfaces"][0])
        self.assertTrue(
            np.allclose(b - a, [0, 0, 5], atol=1e-9)
        )  # no twist despite opposite normals
        spec["surfaces"] = [{"from": "O", "to": "B"}]
        a, b = figure.lateral_surface(spec, figure.validate(spec), spec["surfaces"][0])
        self.assertTrue(np.allclose(b, P["B"]))

    def test_rejects_surface_not_starting_at_a_circle(self):
        for bad in (
            {"from": "A", "to": "B"},
            {"from": "O", "to": "nope"},
            {"from": "O", "to": "O"},
        ):
            spec = tetra_spec()
            spec["surfaces"] = [bad]
            with self.assertRaises(figure.FigureError):
                figure.validate(spec)

    def test_renders_with_surface(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "w.png"
            figure.render(wedge_spec(), out)
            self.assertGreater(out.stat().st_size, 10_000)


class CameraTest(unittest.TestCase):
    def setUp(self):
        self.spec = tetra_spec()
        self.P = figure.validate(self.spec)
        self.segs = [(s["a"], s["b"]) for s in self.spec["segments"]]

    def test_auto_view_beats_a_degenerate_view(self):
        # Looking straight down, B lands on O: a view the picker must not choose.
        top_down = np.array([[1.0, 0], [0, 1.0], [0, 0]])
        self.assertLess(figure.view_score(top_down, self.P, self.segs), 1e-6)
        best = figure.auto_camera(self.P, self.segs)
        self.assertGreater(figure.view_score(best, self.P, self.segs), 0.05)

    def test_fitted_camera_reproduces_source_positions(self):
        size = (1280, 816)
        book = {"A": (486, 355), "B": (626, 158), "C": (758, 291), "D": (727, 409)}
        src = [{"name": n, "u": x / size[0], "v": y / size[1]} for n, (x, y) in book.items()]
        cam = figure.fitted_camera(self.P, src, size)
        self.assertIsNotNone(cam)
        ab = (self.P["B"] - self.P["A"]) @ cam
        self.assertTrue(np.allclose(ab, [626 - 486, -(158 - 355)], atol=1e-6))

    def test_fitted_camera_refuses_too_few_or_coplanar_points(self):
        size = (1000, 1000)
        three = [{"name": n, "u": 0.1 * i, "v": 0.2 * i} for i, n in enumerate("ABC", 1)]
        self.assertIsNone(figure.fitted_camera(self.P, three, size))
        coplanar = [
            {"name": n, "u": 0.1 * i, "v": 0.5 - 0.07 * i * i} for i, n in enumerate("ADCO", 1)
        ]
        self.assertIsNone(figure.fitted_camera(self.P, coplanar, size))


class RenderTest(unittest.TestCase):
    def test_renders_png_for_3d_and_2d(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "t.png"
            self.assertEqual(figure.render(tetra_spec(), out), "auto")
            self.assertEqual(out.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            flat = tetra_spec()
            flat["points"] = [p for p in flat["points"] if p["name"] != "B"]
            flat["segments"] = [s for s in flat["segments"] if "B" not in (s["a"], s["b"])]
            self.assertEqual(figure.render(flat, out), "2d")

    def test_render_refuses_invalid_spec(self):
        spec = tetra_spec()
        spec["segments"][0]["b"] = "nope"
        with tempfile.TemporaryDirectory() as d, self.assertRaises(figure.FigureError):
            figure.render(spec, Path(d) / "t.png")


if __name__ == "__main__":
    unittest.main()
