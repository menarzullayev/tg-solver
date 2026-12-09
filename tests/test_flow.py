"""Calendar chart of a construction flow (decision of 2026-10-31, Variant 3 of @maxkamova_sevinch)."""

import tempfile
import unittest
from pathlib import Path

from tgsolver import flow
from tgsolver.modules.drawing.domain import figure

RHYTHMS = {
    "I": [5, 3, 1, 4, 4, 3, 4],
    "II": [2, 4, 1, 4, 4, 4, 2],
    "III": [2, 3, 4, 4, 6, 3, 6],
    "IV": [4, 5, 6, 6, 4, 3, 1],
    "V": [1, 5, 1, 5, 5, 5, 2],
    "VI": [4, 1, 2, 4, 1, 1, 1],
}
WORKERS = [22, 20, 22, 28, 19, 21, 23]


def rows(order):
    return [list(RHYTHMS[s]) for s in order]


def spec(order, workers=WORKERS):
    empty_graph = {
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
    }
    return {
        "needed": True,
        "title": "Variant 3",
        "points": [],
        "segments": [],
        "circles": [],
        "faces": [],
        "surfaces": [],
        "angles": [],
        "graph": empty_graph,
        "source_image": 0,
        "source_points": [],
        "flow": {"sections": list(order), "durations": rows(order), "workers": list(workers)},
    }


class ScheduleTest(unittest.TestCase):
    def test_original_order_gives_the_confirmed_51_days(self):
        starts, shifts, total = flow.schedule(rows(["I", "II", "III", "IV", "V", "VI"]))
        self.assertEqual(shifts, [5, 9, 1, 5, 10, 5])
        self.assertEqual(starts, [0, 5, 14, 15, 20, 30, 35])
        self.assertEqual(total, 51)

    def test_condition_orders(self):
        self.assertEqual(flow.schedule(rows(["III", "V", "I", "II", "IV", "VI"]))[2], 51)
        self.assertEqual(flow.schedule(rows(["III", "V", "II", "I", "IV", "VI"]))[2], 52)
        self.assertEqual(flow.schedule(rows(["II", "V", "VI", "I", "III", "IV"]))[2], 54)

    def test_workers_per_day(self):
        steps = flow.crew_days(rows(["III", "V", "I", "II", "IV", "VI"]), WORKERS)
        self.assertEqual(
            [(a, w) for a, _, w in steps],
            [
                (0, 22),
                (2, 42),
                (15, 64),
                (18, 42),
                (19, 70),
                (23, 69),
                (30, 47),
                (31, 68),
                (35, 91),
                (46, 63),
                (47, 44),
                (50, 23),
            ],
        )
        self.assertEqual(sum((b - a) * w for a, b, w in steps), 3125)
        self.assertEqual(steps[-1][1], 51)


class ValidateTest(unittest.TestCase):
    def bad(self, change):
        s = spec(["I", "II", "III"])
        change(s["flow"])
        with self.assertRaises(figure.FigureError):
            figure.validate(s)

    def test_good_flow_passes_without_points(self):
        self.assertEqual(figure.validate(spec(["I", "II", "III"])), {})

    def test_broken_flows_are_refused(self):
        self.bad(lambda f: f["durations"][1].pop())  # ragged rows
        self.bad(lambda f: f["durations"].pop())  # a section without a row
        self.bad(lambda f: f["durations"][0].__setitem__(0, -1))  # negative rhythm
        self.bad(lambda f: f["durations"][0].__setitem__(0, True))  # not a number
        self.bad(lambda f: f["workers"].pop())  # one crew size missing
        self.bad(lambda f: f["sections"].__setitem__(1, "I"))  # duplicate section
        self.bad(
            lambda f: f.update(
                sections=[f"S{i}" for i in range(13)], durations=[[1, 1]] * 13, workers=[1, 1]
            )
        )  # too many sections

    def test_no_sections_means_no_flow(self):
        s = spec(["I", "II"])
        s["flow"] = {"sections": [], "durations": [], "workers": []}
        self.assertFalse(flow.is_flow(s))
        with self.assertRaises(figure.FigureError):  # falls back to geometry rules
            figure.validate(s)


class RenderTest(unittest.TestCase):
    def test_draws_with_and_without_workers(self):
        with tempfile.TemporaryDirectory() as d:
            for name, w in (("a.png", WORKERS), ("b.png", [])):
                out = Path(d) / name
                self.assertEqual(
                    figure.render(spec(["III", "V", "I", "II", "IV", "VI"], w), out), "flow"
                )
                self.assertGreater(out.stat().st_size, 10000)


if __name__ == "__main__":
    unittest.main()
