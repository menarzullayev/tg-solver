"""DECISION-009: block chains, trees, Venn diagrams and number lines as figures."""

import copy
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from tgsolver.modules.drawing.infrastructure import figure, scheme

EMPTY = dict(
    rows=[],
    nodes=[],
    sets=dict(names=[], regions=[]),
    line=dict(x_min=0, x_max=1, ticks=[], points=[], spans=[]),
)


def node(top, big, sub="", role="plain"):
    return dict(top=top, big=big, sub=sub, role=role)


def spec(**kw):
    return dict(title=kw.pop("title", ""), scheme={**copy.deepcopy(EMPTY), **kw})


CHAIN = spec(
    kind="chain",
    rows=[
        dict(
            nodes=[
                node("eritma", "500 g", "", "given"),
                node("tuz", "40 g", "500 · 0,08"),
                node("modda", "0,25 mol", "40 : 160"),
            ],
            arrows=["× 8 %", "÷ 160"],
            note="2CuSO₄ + 2H₂O → 2Cu + O₂ + 2H₂SO₄",
            fan=True,
        ),
        dict(
            nodes=[
                node("mis", "16 g"),
                node("kislorod", "2,8 l"),
                node("kislota", "24,5 g", "", "result"),
            ],
            arrows=[],
            note="",
            fan=False,
        ),
    ],
)
TREE = spec(
    kind="tree",
    nodes=[
        dict(id="r", parent="", label="Start", edge="", role="plain"),
        dict(id="a", parent="r", label="Gerb", edge="1/2", role="plain"),
        dict(id="b", parent="r", label="Raqam", edge="1/2", role="result"),
    ],
)
SETS = spec(
    kind="sets",
    sets=dict(
        names=["A", "B", "C"],
        regions=[dict(**{"in": "AB"}, text="5"), dict(**{"in": "none"}, text="U: 25")],
    ),
)
LINE = spec(
    kind="numline",
    line=dict(
        x_min=0,
        x_max=5,
        ticks=[0, 1, 2, 3],
        points=[dict(x=1, label="1", open=True)],
        spans=[
            dict(a=2, b=3, a_inf=False, b_inf=False, open_a=True, open_b=False, label="2 < x ≤ 3")
        ],
    ),
)


class RenderTest(unittest.TestCase):
    def test_every_kind_draws_a_picture(self):
        for name, sp in (("chain", CHAIN), ("tree", TREE), ("sets", SETS), ("numline", LINE)):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / f"{name}.png"
                how = figure.render(sp, path)
                self.assertEqual(how, "scheme", name)
                img = np.array(Image.open(path).convert("RGB"))
                self.assertGreater(
                    (img.sum(2) < 600).sum(), 800, name
                )  # something was drawn on the white

    def test_long_tree_labels_do_not_overlap(self):
        # oliy_matematika_tv 2746584: matrix labels of up to four lines sat on each other
        def n(i, parent, label, edge=""):
            return dict(id=i, parent=parent, label=label, edge=edge, role="plain")

        sc = spec(
            kind="tree",
            nodes=[
                n("r", "", "4A − 5Bᵀ = (−7 −9 −10; 22 11 −23; −12 −6 40)"),
                n("a", "r", "4A = (8 −4 0; 12 16 −8; −12 4 20)", "birinchi"),
                n("b", "r", "5Bᵀ = (15 5 10; −10 5 15; 0 10 −20)", "ikkinchi"),
                n("c", "a", "A = (2 −1 0; 3 4 −2; −3 1 5)"),
                n("d", "b", "Bᵀ = (3 1 2; −2 1 3; 0 2 −4)"),
                n("e", "d", "B = (3 −2 0; 1 1 2; 2 3 −4)", "transponir"),
            ],
        )["scheme"]
        import matplotlib.pyplot as plt

        from tgsolver.modules.drawing.infrastructure import handwrite

        for hand in (False, True):
            if hand:
                handwrite._setup()
            fig = scheme._tree(plt, sc, "1-misol: 4A − 5Bᵀ qanday tuziladi")
            fig.canvas.draw()
            r = fig.canvas.get_renderer()
            boxes = [
                t.get_bbox_patch().get_window_extent(r)
                for t in fig.axes[0].texts
                if t.get_bbox_patch()
            ]
            plt.close(fig)
            self.assertEqual(len(boxes), 6)
            for i, a in enumerate(boxes):
                for b in boxes[i + 1 :]:
                    self.assertFalse(a.overlaps(b), f"hand={hand}: two node boxes overlap")

    def test_hand_version_is_transparent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.png"
            figure.render_hand(CHAIN, path)
            self.assertEqual(np.array(Image.open(path).convert("RGBA"))[2, 2, 3], 0)

    def test_a_scheme_is_recognised_only_with_a_known_kind(self):
        self.assertTrue(scheme.is_scheme(CHAIN))
        self.assertFalse(scheme.is_scheme({"scheme": dict(EMPTY, kind="")}))
        self.assertFalse(scheme.is_scheme({"points": []}))

    def test_the_figure_schema_carries_the_scheme(self):
        self.assertIn("scheme", figure.FIGURE_SCHEMA["required"])
        self.assertIs(figure.FIGURE_SCHEMA["properties"]["scheme"], scheme.SCHEME_SCHEMA)

    def test_old_specs_without_a_scheme_still_draw_as_geometry(self):
        geometry = dict(
            title="",
            points=[
                dict(name="A", x=0, y=0, z=0, show=True),
                dict(name="B", x=3, y=0, z=0, show=True),
            ],
            segments=[dict(a="A", b="B", dashed=False, arrow=False, label="3")],
            circles=[],
            faces=[],
            surfaces=[],
            angles=[],
        )
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(figure.render(geometry, Path(tmp) / "g.png"), "2d")


class ValidationTest(unittest.TestCase):
    def fails(self, sp):
        with self.assertRaises(scheme.SchemeError):
            scheme.validate(sp["scheme"])

    def test_good_schemes_pass(self):
        for sp in (CHAIN, TREE, SETS, LINE):
            scheme.validate(sp["scheme"])

    def test_figure_validate_reports_a_bad_scheme_as_a_figure_error(self):
        bad = copy.deepcopy(CHAIN)
        bad["scheme"]["rows"][0]["nodes"][0]["role"] = "purple"
        with self.assertRaises(figure.FigureError):
            figure.validate(bad)

    def test_chain_limits(self):
        for mutate in (
            lambda s: s["rows"].clear(),  # no rows
            lambda s: s["rows"].extend(copy.deepcopy(s["rows"]) * 3),  # more than 5 rows
            lambda s: s["rows"][0]["nodes"].append(node("x", "1")),  # more than 3 blocks
            lambda s: s["rows"][0]["nodes"].__setitem__(0, node("t" * 70, "1")),  # caption too long
            lambda s: s["rows"][0]["nodes"].__setitem__(0, node("", "")),  # empty block
            lambda s: s["rows"][0]["arrows"].append("extra"),  # more arrows than gaps
            lambda s: s["rows"][0].__setitem__("note", "n" * 170),
        ):
            sp = copy.deepcopy(CHAIN)
            mutate(sp["scheme"])
            self.fails(sp)

    def test_tree_rules(self):
        for mutate in (
            lambda s: s["nodes"].__delitem__(slice(1, None)),  # a single node
            lambda s: s["nodes"][1].__setitem__("parent", "zzz"),  # unknown parent
            lambda s: s["nodes"][1].__setitem__("id", "r"),  # duplicate id
            lambda s: s["nodes"][1].__setitem__("parent", ""),  # two roots
            lambda s: s["nodes"][1].__setitem__("edge", "e" * 30),
        ):
            sp = copy.deepcopy(TREE)
            mutate(sp["scheme"])
            self.fails(sp)

    def test_a_cycle_and_a_deep_tree_are_rejected(self):
        cyc = spec(
            kind="tree",
            nodes=[
                dict(id="r", parent="", label="r", edge="", role="plain"),
                dict(id="a", parent="b", label="a", edge="", role="plain"),
                dict(id="b", parent="a", label="b", edge="", role="plain"),
            ],
        )
        self.fails(cyc)
        deep = spec(
            kind="tree",
            nodes=[
                dict(id=str(i), parent=str(i - 1) if i else "", label=str(i), edge="", role="plain")
                for i in range(9)
            ],
        )
        self.fails(deep)

    def test_sets_rules(self):
        one = copy.deepcopy(SETS)
        one["scheme"]["sets"]["names"] = ["A"]
        self.fails(one)
        bad_region = copy.deepcopy(SETS)
        bad_region["scheme"]["sets"]["regions"].append(dict(**{"in": "XY"}, text="1"))
        self.fails(bad_region)
        two = copy.deepcopy(SETS)
        two["scheme"]["sets"]["names"] = [
            "A",
            "B",
        ]  # "AB" is fine for two sets, "C" regions are not
        two["scheme"]["sets"]["regions"] = [dict(**{"in": "C"}, text="1")]
        self.fails(two)

    def test_numline_rules(self):
        for mutate in (
            lambda ln: ln.update(x_max=0),  # empty range
            lambda ln: ln["spans"][0].update(a=4, b=3),  # reversed span
            lambda ln: ln["spans"][0].update(a=float("nan")),
            lambda ln: ln.update(ticks=list(range(30))),
            lambda ln: ln["points"][0].update(label="l" * 60),
        ):
            sp = copy.deepcopy(LINE)
            mutate(sp["scheme"]["line"])
            self.fails(sp)

    def test_a_label_a_little_over_the_limit_is_still_drawn(self):
        sp = copy.deepcopy(CHAIN)
        sp["scheme"]["rows"][0]["arrows"][0] = (
            "+ neytral. suvi"  # 15 characters where 14 were asked
        )
        sp["scheme"]["rows"][0]["nodes"][0]["big"] = "12345,6789 g/mol"
        scheme.validate(sp["scheme"])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(figure.render(sp, Path(tmp) / "o.png"), "scheme")

    def test_an_infinite_span_may_be_reversed(self):
        sp = copy.deepcopy(LINE)
        sp["scheme"]["line"]["spans"][0].update(a=9, b=3, a_inf=True)
        scheme.validate(sp["scheme"])

    def test_unknown_kind_is_rejected(self):
        self.fails(dict(scheme=dict(EMPTY, kind="pie")))


if __name__ == "__main__":
    unittest.main()


VESSELS = spec(
    kind="vessels",
    vessels=[
        dict(label="NaHCO₃ + K₂CO₃ (1:1)", amount="25 g", role="given", adds="", gas=""),
        dict(
            label="NaNO₃, KNO₃", amount="", role="result", adds="+ HNO₃ (mo'l)", gas="CO₂ ↑ 5,05 l"
        ),
    ],
)


class VesselsTest(unittest.TestCase):
    """DECISION-025 (owner, 2026-12-08): the situation of a chemistry problem as flasks."""

    def test_vessels_draw_a_picture_and_a_pencil_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "v.png"
            self.assertEqual(figure.render(VESSELS, path), "scheme")
            img = np.array(Image.open(path).convert("RGB"))
            self.assertGreater((img.sum(2) < 600).sum(), 800)
            figure.render_hand(VESSELS, Path(tmp) / "h.png")

    def test_vessels_rules(self):
        scheme.validate(VESSELS["scheme"])
        for bad in (
            [],
            [VESSELS["scheme"]["vessels"][0]] * 5,
            [dict(VESSELS["scheme"]["vessels"][0], label=" ")],
            [dict(VESSELS["scheme"]["vessels"][0], role="blue")],
        ):
            with self.assertRaises(scheme.SchemeError):
                scheme.validate(dict(VESSELS["scheme"], vessels=bad))

    def test_the_vessels_field_is_optional(self):
        self.assertNotIn("vessels", scheme.SCHEME_SCHEMA["required"])
        scheme.validate(CHAIN["scheme"])
