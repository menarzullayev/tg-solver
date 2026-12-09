"""Labels of a geometry figure must not sit on each other, on points or on the title
(Milliy_Sertifikat_BMBA 1014645: "12" on a right-angle mark, "60°" against "10"; Math_02010 1788053)."""

import tempfile
import unittest
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
from matplotlib.figure import Figure

from tgsolver.modules.drawing.infrastructure import figure

SAVED = {}
_save = Figure.savefig


def keep(self, *a, **k):
    self.canvas.draw()
    r = self.canvas.get_renderer()
    ax = self.axes[0]
    SAVED["boxes"] = [
        (t.get_text(), t.get_window_extent(r)) for t in ax.texts if t.get_text().strip()
    ]
    SAVED["title"] = ax.title.get_window_extent(r) if ax.title.get_text() else None
    return _save(self, *a, **k)


def pt(name, x, y, z=0.0, show=True):
    return {"name": name, "x": x, "y": y, "z": z, "show": show}


def seg(a, b, label="", dashed=False):
    return {"a": a, "b": b, "dashed": dashed, "arrow": False, "label": label}


def spec(points, segments, angles=(), title=""):
    return {
        "needed": True,
        "points": points,
        "segments": segments,
        "circles": [],
        "surfaces": [],
        "faces": [],
        "angles": list(angles),
        "title": title,
        "source_image": 0,
        "source_points": [],
        "graph": {
            "functions": [],
            "curves": [],
            "x_min": 0,
            "x_max": 0,
            "y_min": 0,
            "y_max": 0,
            "equal": False,
            "marks": [],
            "lines": [],
            "fills": [],
        },
        "flow": {"sections": [], "durations": [], "workers": []},
        "plan": {"boundary": [], "items": [], "roads": []},
    }


class LabelLayoutTest(unittest.TestCase):
    def setUp(self):
        Figure.savefig = keep
        self.addCleanup(setattr, Figure, "savefig", _save)
        SAVED.clear()

    def draw(self, s):
        with tempfile.TemporaryDirectory() as d:
            figure.render(s, Path(d) / "f.png")
        return SAVED["boxes"], SAVED["title"]

    def assert_apart(self, boxes):
        for i, (ta, a) in enumerate(boxes):
            for tb, b in boxes[i + 1 :]:
                self.assertFalse(a.overlaps(b), f"{ta!r} overlaps {tb!r}")

    def test_crowded_labels_at_one_corner_do_not_overlap(self):
        # four short segments meeting at B, each labelled, plus an angle label there
        s = spec(
            [pt("A", 0, 0), pt("B", 4, 0), pt("C", 4, 0.6), pt("D", 4.6, 0.3), pt("E", 3.4, 0.5)],
            [seg("A", "B", "14"), seg("B", "C", "12"), seg("B", "D", "10"), seg("B", "E", "√124")],
            [{"at": "B", "from": "D", "to": "C", "right": False, "label": "60°"}],
        )
        self.assert_apart(self.draw(s)[0])

    def test_a_label_does_not_cover_a_point_name(self):
        # the old layout put "20 cm" right over the name of the midpoint M (TVfizika_group 211032)
        s = spec(
            [pt("q1", 0, 0), pt("M", 10, 0), pt("q2", 20, 0), pt("C", 10, 17.3)],
            [
                seg("q1", "q2", "20 cm"),
                seg("C", "M", "", True),
                seg("q1", "C", "20 cm"),
                seg("C", "q2", "20 cm"),
            ],
        )
        self.assert_apart(self.draw(s)[0])

    def test_a_flat_figure_keeps_its_labels_off_the_title(self):
        s = spec(
            [pt("A", 0, 0), pt("M2", 18, 0), pt("M1", 48, 0), pt("B", 78, 0)],
            [seg("A", "M2", "18"), seg("M2", "M1"), seg("M1", "B", "30")],
            title="A va B orasidagi uchrashuv joylari",
        )
        boxes, title = self.draw(s)
        self.assert_apart(boxes)
        for text, b in boxes:
            self.assertFalse(b.overlaps(title), f"{text!r} overlaps the title")

    def test_neighbouring_angle_labels_keep_a_gap_in_the_hand_drawing(self):
        # IDC_chat 166500: "60°" of C touched "150°" of B and read as "60°150°" on the notebook page
        r3 = 3**0.5
        s = spec(
            [pt("C", 0, 0), pt("D", 10, 0), pt("B", 1, r3), pt("A", 7, 3 * r3), pt("E", 5, 5 * r3)],
            [
                seg("A", "B"),
                seg("B", "C", "2"),
                seg("C", "D", "10"),
                seg("D", "A", "x=6"),
                seg("B", "E", "8", True),
                seg("A", "E", "4", True),
            ],
            [
                {"at": "A", "from": "B", "to": "D", "right": True, "label": ""},
                {"at": "B", "from": "A", "to": "C", "right": False, "label": "150°"},
                {"at": "C", "from": "B", "to": "D", "right": False, "label": "60°"},
                {"at": "D", "from": "A", "to": "C", "right": False, "label": "60°"},
            ],
        )
        with tempfile.TemporaryDirectory() as d:
            figure.render_hand(s, Path(d) / "f.png")
        boxes = SAVED["boxes"]
        for i, (ta, a) in enumerate(boxes):
            for tb, b in boxes[i + 1 :]:
                self.assertFalse(a.padded(2).overlaps(b), f"{ta!r} touches {tb!r}")

    def test_hidden_points_get_no_name(self):
        s = spec([pt("A", 0, 0), pt("B", 3, 0), pt("H1", 1, 1, show=False)], [seg("A", "B", "3")])
        self.assertEqual(sorted(t for t, _ in self.draw(s)[0]), ["3", "A", "B"])


if __name__ == "__main__":
    unittest.main()
