"""Site plan scheme + DXF (decision of 2026-11-01: AutoCAD tasks get text, a clean scheme and a DXF)."""

import tempfile
import unittest
from pathlib import Path

from tgsolver import plan
from tgsolver.modules.drawing.domain import figure
from tgsolver.service import Service

PLAN = {
    "boundary": [[0, 0], [80, 0], [80, 120], [0, 110]],
    "items": [
        {
            "kind": "building",
            "label": "Rektorat",
            "points": [[15, 55], [65, 55], [65, 75], [15, 75]],
            "cx": 0,
            "cy": 0,
            "r": 0,
        },
        {"kind": "plaza", "label": "", "points": [], "cx": 40, "cy": 95, "r": 8},
        {
            "kind": "parking",
            "label": "P",
            "points": [[5, 5], [30, 5], [30, 25], [5, 25]],
            "cx": 0,
            "cy": 0,
            "r": 0,
        },
    ],
    "roads": [
        {"kind": "road", "width": 6, "points": [[40, 0], [40, 45], [70, 45]], "label": "Kirish"},
        {"kind": "path", "width": 2, "points": [[40, 75], [40, 87]], "label": ""},
    ],
}


def spec(p=None):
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
    import copy

    return {
        "needed": True,
        "title": "Bosh reja",
        "points": [],
        "segments": [],
        "circles": [],
        "faces": [],
        "surfaces": [],
        "angles": [],
        "graph": empty_graph,
        "source_image": 0,
        "source_points": [],
        "flow": {"sections": [], "durations": [], "workers": []},
        "plan": copy.deepcopy(p or PLAN),
    }


class ValidateTest(unittest.TestCase):
    def bad(self, change):
        s = spec()
        change(s["plan"])
        with self.assertRaises(figure.FigureError):
            figure.validate(s)

    def test_good_plan_passes(self):
        self.assertEqual(figure.validate(spec()), {})

    def test_broken_plans_are_refused(self):
        self.bad(lambda p: p["roads"][0].update(kind="railway"))  # unknown road kind
        self.bad(lambda p: p["roads"][0].update(width=0))  # no width
        self.bad(lambda p: p["roads"][0].update(width=True))  # not a number
        self.bad(lambda p: p["roads"][0].update(points=[[1, 1]]))  # one point is no road
        self.bad(lambda p: p["roads"][0].update(points=[[1, 1], [1, 1]]))  # zero-length segment
        self.bad(lambda p: p["items"][0].update(points=[[0, 0], [1, 1]]))  # polygon of two points
        self.bad(lambda p: p["items"][0].update(kind="castle"))
        self.bad(lambda p: p["items"][1].update(r=-3))
        self.bad(lambda p: p.update(boundary=[[0, 0], [1, float("inf")], [2, 2]]))
        self.bad(lambda p: p.update(items=[], roads=[]) or p.update(boundary=[]))  # empty plan

    def test_no_items_or_roads_is_not_a_plan(self):
        self.assertFalse(plan.is_plan({"plan": {"boundary": [], "items": [], "roads": []}}))
        self.assertFalse(plan.is_plan({}))


class OutputTest(unittest.TestCase):
    def test_png_and_dxf(self):
        import ezdxf

        with tempfile.TemporaryDirectory() as d:
            png, dxf = Path(d) / "p.png", Path(d) / "p.dxf"
            self.assertEqual(figure.render(spec(), png), "plan")
            self.assertGreater(png.stat().st_size, 10000)
            plan.write_dxf(spec(), dxf)
            doc = ezdxf.readfile(dxf)
            self.assertEqual(doc.units, ezdxf.units.M)
            layers = {l.dxf.name for l in doc.layers}
            self.assertTrue(
                {"YOL_OQI", "YOL", "TROTUAR", "BINO", "MAYDON", "TURARGOH", "CHEGARA"} <= layers
            )
            msp = doc.modelspace()
            edges = [e for e in msp.query("LWPOLYLINE") if e.dxf.layer == "YOL"]
            self.assertEqual(len(edges), 2)
            # the first leg runs along x = 40, so the two edges sit 3 m to each side of it
            self.assertEqual(
                sorted(round(e.get_points("xy")[0][0], 6) for e in edges), [37.0, 43.0]
            )
            self.assertEqual(len(msp.query("CIRCLE")), 1)


class FakeTg:
    def __init__(self):
        self.calls = []

    def call(self, tool, args, timeout=120):
        self.calls.append((tool, args))
        return {"sent": True}

    def close(self):
        pass


class SendFilesTest(unittest.TestCase):
    def test_dxf_is_sent_only_when_it_was_written_for_this_answer(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)  # runs after the database is closed
        if True:
            svc = Service({"data_dir": tmp.name, "mcp_server": "x", "drafts_chat": "me"})
            self.addCleanup(svc.store.db.close)
            svc.tg = FakeTg()
            figs = svc.draw([spec()], "grp", 7, [])
            self.assertTrue(figs[1][0].with_suffix(".dxf").exists())
            svc.send_files("grp", {n: p for n, (p, _) in figs.items()})
            self.assertEqual([t for t, _ in svc.tg.calls], ["send_file"])
            # an ordinary figure drawn later under the same name must not drag the old DXF along
            geo = spec()
            geo["plan"] = {"boundary": [], "items": [], "roads": []}
            geo.update(
                points=[
                    {"name": "A", "x": 0, "y": 0, "z": 0, "show": True},
                    {"name": "B", "x": 1, "y": 0, "z": 0, "show": True},
                ],
                segments=[{"a": "A", "b": "B", "dashed": False, "arrow": False, "label": ""}],
            )
            figs = svc.draw([geo], "grp", 7, [])
            self.assertFalse(figs[1][0].with_suffix(".dxf").exists())
            svc.tg.calls.clear()
            svc.send_files("grp", {n: p for n, (p, _) in figs.items()})
            self.assertEqual(svc.tg.calls, [])


if __name__ == "__main__":
    unittest.main()
