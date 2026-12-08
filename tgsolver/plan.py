"""Site plan (bosh reja) as a clean schematic PNG and as a layered DXF for AutoCAD.

The model gives only geometry in metres: the site boundary, the existing items (buildings,
green areas, parking, plazas ...) and the proposed roads and paths as centre lines with a
width. Both outputs are drawn here from that data, never from model-written code.
"""

import itertools
import math
from typing import Any

MAX_ITEMS, MAX_ROADS, MAX_VERTICES = 40, 20, 60
KINDS = {  # kind: (label in the legend, fill colour, DXF layer, ACI colour)
    "building": ("Bino", "#d9d9d9", "BINO", 8),
    "green": ("Yashil zona", "#8fd18f", "YASHIL", 3),
    "parking": ("Avtoturargoh", "#b3b3b3", "TURARGOH", 9),
    "plaza": ("Maydon", "#f3e3b5", "MAYDON", 2),
    "water": ("Suv", "#9ecae1", "SUV", 5),
    "sport": ("Sport maydoni", "#f4a582", "SPORT", 30),
    "other": ("Boshqa", "#efefef", "BOSHQA", 7),
}
ROADS = {  # kind: (legend, colour, edge layer, ACI)
    "road": ("Avtomobil yo'li", "#6e6e6e", "YOL", 251),
    "fire": ("Yong'in yo'li", "#9a9a9a", "YONGIN_YOLI", 1),
    "path": ("Piyoda yo'lagi", "#d8b98a", "TROTUAR", 42),
}

_XY = {"type": "array", "items": {"type": "array", "items": {"type": "number"}}}
PLAN_SCHEMA = {
    "type": "object",
    "required": ["boundary", "items", "roads"],
    "properties": {
        "boundary": _XY,
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["kind", "label", "points", "cx", "cy", "r"],
                "properties": {
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "label": {"type": "string"},
                    "points": _XY,
                    "cx": {"type": "number"},
                    "cy": {"type": "number"},
                    "r": {"type": "number"},
                },
            },
        },
        "roads": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["kind", "width", "points", "label"],
                "properties": {
                    "kind": {"type": "string", "enum": list(ROADS)},
                    "width": {"type": "number"},
                    "points": _XY,
                    "label": {"type": "string"},
                },
            },
        },
    },
}


class PlanError(ValueError):
    pass


def is_plan(spec: Any) -> bool:
    p = spec.get("plan") or {}
    return bool(p.get("roads") or p.get("items"))


def _num(v: Any, what: Any, lo: Any = -1e5, hi: Any = 1e5) -> Any:
    if (
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or not math.isfinite(v)
        or not lo <= v <= hi
    ):
        raise PlanError(f"bad number in {what}: {v!r}")
    return float(v)


def _pts(raw: Any, what: Any, least: Any) -> Any:
    if not least <= len(raw or []) <= MAX_VERTICES:
        raise PlanError(f"{what}: need {least}..{MAX_VERTICES} points")
    out = []
    for p in raw:
        if len(p) != 2:
            raise PlanError(f"{what}: a point is [x, y]")
        out.append((_num(p[0], what), _num(p[1], what)))
    return out


def validate(plan: dict[str, Any]) -> dict[str, Any]:
    """Clean copy of the plan; raise PlanError when it cannot be drawn safely."""
    boundary = _pts(plan.get("boundary"), "boundary", 3) if plan.get("boundary") else []
    items, roads = [], []
    if len(plan.get("items") or []) > MAX_ITEMS or len(plan.get("roads") or []) > MAX_ROADS:
        raise PlanError("too many items or roads")
    for it in plan.get("items") or []:
        if it.get("kind") not in KINDS:
            raise PlanError(f"unknown item kind {it.get('kind')!r}")
        if len(str(it.get("label", ""))) > 24:
            raise PlanError("item label too long")
        r = _num(it.get("r", 0), "radius", 0, 1e4)
        clean = {"kind": it["kind"], "label": str(it.get("label", ""))}
        if r > 0:
            clean.update(cx=_num(it.get("cx"), "cx"), cy=_num(it.get("cy"), "cy"), r=r)
        else:
            clean["points"] = _pts(it.get("points"), f"item {clean['label']}", 3)
        items.append(clean)
    for rd in plan.get("roads") or []:
        if rd.get("kind") not in ROADS:
            raise PlanError(f"unknown road kind {rd.get('kind')!r}")
        width = _num(rd.get("width"), "road width", 0.5, 40)
        pts = _pts(rd.get("points"), "road", 2)
        if any(math.dist(a, b) < 1e-6 for a, b in itertools.pairwise(pts)):
            raise PlanError("road has two equal consecutive points")
        roads.append(
            {
                "kind": rd["kind"],
                "width": width,
                "points": pts,
                "label": str(rd.get("label", ""))[:24],
            }
        )
    if not items and not roads:
        raise PlanError("empty plan")
    return {"boundary": boundary, "items": items, "roads": roads}


def _extent(plan: Any) -> Any:
    xs, ys = [], []
    for x, y in plan["boundary"]:
        xs.append(x)
        ys.append(y)
    for it in plan["items"]:
        if "r" in it:
            xs += [it["cx"] - it["r"], it["cx"] + it["r"]]
            ys += [it["cy"] - it["r"], it["cy"] + it["r"]]
        else:
            xs += [p[0] for p in it["points"]]
            ys += [p[1] for p in it["points"]]
    for rd in plan["roads"]:
        xs += [p[0] for p in rd["points"]]
        ys += [p[1] for p in rd["points"]]
    return min(xs), max(xs), min(ys), max(ys)


def _centre(it: Any) -> Any:
    if "r" in it:
        return it["cx"], it["cy"]
    xs, ys = zip(*it["points"])
    return sum(xs) / len(xs), sum(ys) / len(ys)


def render(spec: Any, out_path: Any) -> str:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Circle, Patch, Polygon

    plan = validate(spec["plan"])
    x0, x1, y0, y1 = _extent(plan)
    w, h = max(x1 - x0, 1), max(y1 - y0, 1)
    fig_w = 8.0
    fig_h = min(12.0, max(5.0, fig_w * h / w + 1.2))
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=170)
    pad = 0.05 * max(w, h)
    ax.set_xlim(x0 - pad, x1 + pad)
    ax.set_ylim(y0 - pad, y1 + pad)
    ax.set_aspect("equal")
    ax.axis("off")
    if plan["boundary"]:
        ax.add_patch(
            Polygon(
                plan["boundary"], closed=True, fill=False, ec="#222", lw=1.6, ls=(0, (6, 2, 1, 2))
            )
        )
    for it in plan["items"]:
        _, colour, _, _ = KINDS[it["kind"]]
        if "r" in it:
            ax.add_patch(
                Circle((it["cx"], it["cy"]), it["r"], fc=colour, ec="#333", lw=0.8, zorder=2)
            )
        else:
            ax.add_patch(Polygon(it["points"], closed=True, fc=colour, ec="#333", lw=0.8, zorder=2))
    fig.canvas.draw()
    unit = (
        (ax.transData.transform((1, 0))[0] - ax.transData.transform((0, 0))[0]) * 72 / fig.dpi
    )  # pt per m
    for rd in plan["roads"]:
        _, colour, _, _ = ROADS[rd["kind"]]
        xs, ys = zip(*rd["points"])
        ax.plot(
            xs,
            ys,
            color=colour,
            lw=max(rd["width"] * unit, 1.2),
            solid_capstyle="butt",
            solid_joinstyle="round",
            zorder=3,
        )
        if rd["kind"] != "path":
            ax.plot(xs, ys, color="white", lw=0.7, ls=(0, (5, 4)), zorder=4)
    for it in plan["items"]:
        if it["label"]:
            cx, cy = _centre(it)
            ax.text(
                cx,
                cy,
                it["label"],
                ha="center",
                va="center",
                fontsize=7.5,
                zorder=5,
                bbox={"fc": "white", "ec": "none", "alpha": 0.7, "pad": 1},
            )
    # scale bar of a round length about a fifth of the width
    step = 10 ** math.floor(math.log10(w / 5))
    bar = min((m * step for m in (1, 2, 5, 10)), key=lambda v: abs(v - w / 5))
    bx, by = x0, y0 - pad * 0.6
    ax.plot([bx, bx + bar], [by, by], color="#222", lw=3, solid_capstyle="butt", clip_on=False)
    ax.text(bx + bar / 2, by + pad * 0.15, f"{bar:g} m", ha="center", va="bottom", fontsize=8)
    used_items = list(dict.fromkeys(it["kind"] for it in plan["items"]))
    used_roads: dict[Any, set[Any]] = {}
    for rd in plan["roads"]:
        used_roads.setdefault(rd["kind"], set()).add(rd["width"])
    handles: list[Any] = [Patch(fc=KINDS[k][1], ec="#333", label=KINDS[k][0]) for k in used_items]
    handles += [
        Line2D(
            [],
            [],
            color=ROADS[k][1],
            lw=5,
            label=f"{ROADS[k][0]} ({', '.join(f'{v:g}' for v in sorted(ws))} m)",
        )
        for k, ws in used_roads.items()
    ]
    if plan["boundary"]:
        handles.append(
            Line2D([], [], color="#222", lw=1.4, ls=(0, (6, 2, 1, 2)), label="Uchastka chegarasi")
        )
    ax.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.01),
        ncol=2,
        fontsize=8,
        frameon=False,
    )
    title = str(spec.get("title") or "Bosh reja: ichki yo'llar")
    ax.set_title(title, fontsize=12, fontweight="bold")
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)
    return "plan"


def write_dxf(spec: Any, out_path: Any) -> str:
    """Layered DXF in metres: road centre lines and edges, items, labels."""
    import ezdxf
    from ezdxf.math import offset_vertices_2d

    plan = validate(spec["plan"])
    doc = ezdxf.new("R2010", setup=True)  # type: ignore[attr-defined]  # ezdxf exports new without a stub export
    doc.units = ezdxf.units.M
    msp = doc.modelspace()

    def layer(name: Any, colour: Any, linetype: Any = "Continuous") -> Any:
        if name not in doc.layers:
            doc.layers.add(name, color=colour, linetype=linetype)
        return name

    if plan["boundary"]:
        msp.add_lwpolyline(
            plan["boundary"], close=True, dxfattribs={"layer": layer("CHEGARA", 7, "DASHDOT")}
        )
    for it in plan["items"]:
        _, _, lay, aci = KINDS[it["kind"]]
        attrs = {"layer": layer(lay, aci)}
        if "r" in it:
            msp.add_circle((it["cx"], it["cy"]), it["r"], dxfattribs=attrs)
        else:
            msp.add_lwpolyline(it["points"], close=True, dxfattribs=attrs)
        if it["label"]:
            cx, cy = _centre(it)
            t = msp.add_text(it["label"], height=1.5, dxfattribs={"layer": layer("MATN", 7)})
            t.set_placement((cx, cy), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    for rd in plan["roads"]:
        _, _, lay, aci = ROADS[rd["kind"]]
        msp.add_lwpolyline(rd["points"], dxfattribs={"layer": layer("YOL_OQI", 1, "CENTER")})
        for side in (1, -1):
            edge = list(
                offset_vertices_2d(rd["points"], offset=side * rd["width"] / 2, closed=False)
            )
            msp.add_lwpolyline([(v.x, v.y) for v in edge], dxfattribs={"layer": layer(lay, aci)})
    doc.saveas(out_path)
    return str(out_path)
