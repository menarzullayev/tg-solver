"""Explaining diagrams that are not geometry: block chains (a mole chain of a chemistry problem, a mass balance, a
process), probability trees, Venn diagrams, number lines and vessels (the situation of a chemistry problem: what is in
each flask, what is added, which gas leaves; owner, 2026-12-08). DECISION-009 (2026-11-20): every task that a picture
explains gets one, drawn like by hand in the notebook.

As everywhere in tgsolver/, the model gives only data (never drawing code) and this module validates it and draws it.
Colours come from the three of figure.py (navy, red, blue), so the pencil version recolours them like any figure.
"""

import math
import textwrap
from collections.abc import Callable
from typing import Any

import numpy as np

KINDS = ("chain", "tree", "sets", "numline", "vessels")
INK, RED, BLUE = "#1F3864", "#C00000", "#2E75B6"
ROLE = {"plain": INK, "given": BLUE, "result": RED}
MAX_ROWS, MAX_PER_ROW, MAX_TREE_NODES, MAX_DEPTH, MAX_VESSELS = (
    5,
    3,
    31,
    6,
    4,
)  # 3 blocks a row: four were too narrow for their text
LIMITS = {
    "top": 28,
    "big": 16,
    "sub": 28,
    "note": 80,
    "arrow": 14,
    "label": 24,
    "edge": 14,
    "text": 20,
    "name": 12,
    "amount": 16,
    "adds": 16,
    "gas": 16,
}

_NODE = {
    "type": "object",
    "required": ["top", "big", "sub", "role"],
    "properties": {
        "top": {"type": "string"},
        "big": {"type": "string"},
        "sub": {"type": "string"},
        "role": {"type": "string"},
    },
}
SCHEME_SCHEMA = {
    "type": "object",
    "required": ["kind", "rows", "nodes", "sets", "line"],
    "properties": {
        "kind": {"type": "string"},
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["nodes", "arrows", "note", "fan"],
                "properties": {
                    "nodes": {"type": "array", "items": _NODE},
                    "arrows": {"type": "array", "items": {"type": "string"}},
                    "note": {"type": "string"},
                    "fan": {"type": "boolean"},
                },
            },
        },
        "nodes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "parent", "label", "edge", "role"],
                "properties": {
                    "id": {"type": "string"},
                    "parent": {"type": "string"},
                    "label": {"type": "string"},
                    "edge": {"type": "string"},
                    "role": {"type": "string"},
                },
            },
        },
        "sets": {
            "type": "object",
            "required": ["names", "regions"],
            "properties": {
                "names": {"type": "array", "items": {"type": "string"}},
                "regions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["in", "text"],
                        "properties": {"in": {"type": "string"}, "text": {"type": "string"}},
                    },
                },
            },
        },
        "line": {
            "type": "object",
            "required": ["x_min", "x_max", "ticks", "points", "spans"],
            "properties": {
                "x_min": {"type": "number"},
                "x_max": {"type": "number"},
                "ticks": {"type": "array", "items": {"type": "number"}},
                "points": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["x", "label", "open"],
                        "properties": {
                            "x": {"type": "number"},
                            "label": {"type": "string"},
                            "open": {"type": "boolean"},
                        },
                    },
                },
                "spans": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["a", "b", "a_inf", "b_inf", "open_a", "open_b", "label"],
                        "properties": {
                            "a": {"type": "number"},
                            "b": {"type": "number"},
                            "a_inf": {"type": "boolean"},
                            "b_inf": {"type": "boolean"},
                            "open_a": {"type": "boolean"},
                            "open_b": {"type": "boolean"},
                            "label": {"type": "string"},
                        },
                    },
                },
            },
        },
        # optional, so the specs of the other kinds stay as they were
        "vessels": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["label", "amount", "role", "adds", "gas"],
                "properties": {
                    "label": {"type": "string"},
                    "amount": {"type": "string"},
                    "role": {"type": "string"},
                    "adds": {"type": "string"},
                    "gas": {"type": "string"},
                },
            },
        },
    },
}


class SchemeError(ValueError):
    pass


def is_scheme(spec: Any) -> bool:
    return (spec.get("scheme") or {}).get("kind") in KINDS


def _text(v: Any, what: Any, limit: Any) -> Any:
    """The text, or SchemeError when it is more than twice the limit the prompt asks for. A little over (a label of 15
    characters where 14 were asked) is wrapped or shrunk when drawn: one character must not cost the whole figure."""
    s = str(v if v is not None else "")
    if len(s) > 2 * limit:
        raise SchemeError(f"{what} too long ({len(s)} > {2 * limit}): {s[:30]!r}")
    return s


def _num(v: Any, what: Any) -> Any:
    if (
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or not math.isfinite(v)
        or abs(v) > 1e6
    ):
        raise SchemeError(f"bad number in {what}: {v!r}")
    return float(v)


def validate(sc: dict[str, Any]) -> None:
    """Raise SchemeError when the scheme cannot be drawn safely."""
    kind = sc.get("kind")
    if kind == "chain":
        rows = sc.get("rows") or []
        if not 1 <= len(rows) <= MAX_ROWS:
            raise SchemeError(f"a chain needs 1..{MAX_ROWS} rows, got {len(rows)}")
        for r in rows:
            nodes = r.get("nodes") or []
            if not 1 <= len(nodes) <= MAX_PER_ROW:
                raise SchemeError(f"a row needs 1..{MAX_PER_ROW} blocks, got {len(nodes)}")
            for n in nodes:
                for k in ("top", "big", "sub"):
                    _text(n.get(k), k, LIMITS[k])
                if not (n.get("top") or n.get("big")):
                    raise SchemeError("an empty block")
                if n.get("role") not in ROLE:
                    raise SchemeError(f"role must be one of {sorted(ROLE)}, got {n.get('role')!r}")
            if len(r.get("arrows") or []) > max(0, len(nodes) - 1):
                raise SchemeError("more arrows than gaps between blocks")
            for a in r.get("arrows") or []:
                _text(a, "arrow label", LIMITS["arrow"])
            _text(r.get("note"), "note", LIMITS["note"])
    elif kind == "tree":
        nodes = sc.get("nodes") or []
        if not 2 <= len(nodes) <= MAX_TREE_NODES:
            raise SchemeError(f"a tree needs 2..{MAX_TREE_NODES} nodes, got {len(nodes)}")
        ids = [str(n.get("id", "")) for n in nodes]
        if "" in ids or len(set(ids)) != len(ids):
            raise SchemeError("tree node ids must be non-empty and unique")
        roots = [n for n in nodes if not n.get("parent")]
        if len(roots) != 1:
            raise SchemeError(f"a tree needs exactly one root, got {len(roots)}")
        for n in nodes:
            _text(n.get("label"), "node label", LIMITS["label"])
            _text(n.get("edge"), "edge label", LIMITS["edge"])
            if n.get("parent") and n["parent"] not in ids:
                raise SchemeError(f"unknown parent {n['parent']!r}")
            if n.get("role") not in ROLE:
                raise SchemeError(f"role must be one of {sorted(ROLE)}, got {n.get('role')!r}")
        depth = _depths(nodes)
        if max(depth.values()) > MAX_DEPTH:
            raise SchemeError(f"tree deeper than {MAX_DEPTH}")
    elif kind == "sets":
        s = sc.get("sets") or {}
        names = s.get("names") or []
        if not 2 <= len(names) <= 3:
            raise SchemeError("a Venn diagram needs 2 or 3 sets")
        for n in names:
            _text(n, "set name", LIMITS["name"])
        letters = "ABC"[: len(names)]
        allowed = {"none"} | {
            "".join(c) for k in range(1, len(names) + 1) for c in _combos(letters, k)
        }
        for r in s.get("regions") or []:
            if r.get("in") not in allowed:
                raise SchemeError(f"region {r.get('in')!r} is not one of {sorted(allowed)}")
            _text(r.get("text"), "region text", LIMITS["text"])
    elif kind == "numline":
        ln = sc.get("line") or {}
        x0, x1 = _num(ln.get("x_min"), "x_min"), _num(ln.get("x_max"), "x_max")
        if x1 - x0 < 1e-9:
            raise SchemeError("x_max must exceed x_min")
        if (
            len(ln.get("ticks") or []) > 20
            or len(ln.get("points") or []) > 10
            or len(ln.get("spans") or []) > 5
        ):
            raise SchemeError("too many ticks, points or spans")
        for t in ln.get("ticks") or []:
            _num(t, "tick")
        for p in ln.get("points") or []:
            _num(p.get("x"), "point")
            _text(p.get("label"), "point label", LIMITS["label"])
        for s in ln.get("spans") or []:
            _num(s.get("a"), "span a"), _num(s.get("b"), "span b")
            _text(s.get("label"), "span label", LIMITS["label"])
            if not s.get("a_inf") and not s.get("b_inf") and s["a"] > s["b"]:
                raise SchemeError("a span must go from the smaller to the larger end")
    elif kind == "vessels":
        vs = sc.get("vessels") or []
        if not 1 <= len(vs) <= MAX_VESSELS:
            raise SchemeError(f"vessels needs 1..{MAX_VESSELS} vessels, got {len(vs)}")
        for v in vs:
            if not str(v.get("label") or "").strip():
                raise SchemeError("a vessel without a label")
            for k in ("label", "amount", "adds", "gas"):
                _text(v.get(k), k, LIMITS[k])
            if v.get("role") not in ROLE:
                raise SchemeError(f"role must be one of {sorted(ROLE)}, got {v.get('role')!r}")
    else:
        raise SchemeError(f"unknown scheme kind {kind!r}")


def _combos(letters: Any, k: Any) -> Any:
    from itertools import combinations

    return combinations(letters, k)


def _depths(nodes: Any) -> Any:
    parent = {str(n["id"]): str(n.get("parent") or "") for n in nodes}
    depth = {}
    for i in parent:
        d, cur, seen = 0, i, set()
        while parent[cur]:
            if cur in seen:
                raise SchemeError("the tree has a cycle")
            seen.add(cur)
            cur, d = parent[cur], d + 1
        depth[i] = d
    return depth


def _wrap(s: Any, width: Any) -> Any:
    return "\n".join(textwrap.wrap(s, width)) if s else ""


def render(spec: dict[str, Any], out_path: Any) -> str:
    """Draw the scheme to a PNG; returns 'scheme'."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from tgsolver import labels

    sc = spec["scheme"]
    validate(sc)
    fig = {"chain": _chain, "tree": _tree, "sets": _sets, "numline": _numline, "vessels": _vessels}[
        sc["kind"]
    ](plt, sc, spec.get("title", ""))
    fig.savefig(out_path, bbox_inches="tight", **labels.save_kwargs())
    plt.close(fig)
    return "scheme"


def _box(ax: Any, x: Any, y: Any, w: Any, h: Any, colour: Any, lw: Any = 1.8) -> Any:
    from matplotlib.patches import FancyBboxPatch

    ax.add_patch(
        FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0,rounding_size=1.6",
            fc="none",
            ec=colour,
            lw=lw,
            zorder=2,
        )
    )


def _arrow(ax: Any, x0: Any, y0: Any, x1: Any, y1: Any, colour: Any = INK, lw: Any = 1.8) -> Any:
    ax.annotate(
        "",
        (x1, y1),
        (x0, y0),
        arrowprops={"arrowstyle": "-|>", "color": colour, "lw": lw, "shrinkA": 0, "shrinkB": 0},
    )


def _chain(plt: Any, sc: Any, title: Any) -> Any:
    rows = sc["rows"]
    cols = max(len(r["nodes"]) for r in rows)
    W, bw, bh, gap = 100.0, 0.0, 13.0, 10.0
    bw = (W - (cols - 1) * 14.0) / cols  # room between blocks for the arrow and its label
    notes = [bool(r.get("note")) for r in rows]
    y = 6.0 if title else 1.0
    layout = []
    for i, r in enumerate(rows):
        layout.append(y)
        y += bh
        if i < len(rows) - 1:
            y += gap + (7.0 if notes[i] else 0.0)
    total = y + 1.0
    fig, ax = plt.subplots(figsize=(6.4, max(1.6, 6.4 * total / W)), dpi=200)
    ax.set_xlim(0, W)
    ax.set_ylim(total, 0)
    ax.axis("off")
    if title:
        ax.text(W / 2, 1.6, title, fontsize=11, color=INK, ha="center", va="center")
    for i, r in enumerate(rows):
        k = len(r["nodes"])
        step = (W - bw) / (k - 1) if k > 1 else 0
        xs = [(W - bw) / 2 if k == 1 else j * step for j in range(k)]
        y0 = layout[i]
        for x, n in zip(xs, r["nodes"]):
            c = ROLE[n["role"]]
            _box(ax, x, y0, bw, bh, c)
            lines = [
                (n.get("top"), 8.0, "normal", y0 + 2.6),
                (n.get("sub"), 8.0, "normal", y0 + bh - 2.4),
            ]
            for s, size, weight, yy in lines:
                if s:
                    ax.text(
                        x + bw / 2,
                        yy,
                        _wrap(s, 19),
                        fontsize=size,
                        color=c,
                        ha="center",
                        va="center",
                    )
            if n.get("big"):
                size = float(
                    13 if len(n["big"]) <= 10 else max(7.5, 13 * 10 / len(n["big"]))
                )  # a long number shrinks to fit its block
                ax.text(
                    x + bw / 2,
                    y0 + bh / 2 + (0.2 if n.get("top") or n.get("sub") else 0),
                    n["big"],
                    fontsize=size,
                    color=c,
                    ha="center",
                    va="center",
                    fontweight="bold",
                )
        for j, lab in enumerate(r.get("arrows") or []):
            xa, xb = xs[j] + bw, xs[j + 1]
            _arrow(ax, xa + 0.4, y0 + bh / 2, xb - 0.4, y0 + bh / 2, INK)
            if lab:
                ax.text(
                    (xa + xb) / 2,
                    y0 + bh / 2 - 2.4 - (1.6 if len(lab) > 11 else 0),
                    _wrap(lab, 11),
                    fontsize=8.5,
                    color=INK,
                    ha="center",
                    va="center",
                )
        if i < len(rows) - 1:
            nxt = rows[i + 1]
            k2 = len(nxt["nodes"])
            step2 = (W - bw) / (k2 - 1) if k2 > 1 else 0
            xs2 = [(W - bw) / 2 if k2 == 1 else j * step2 for j in range(k2)]
            ybot = y0 + bh
            if r.get("note"):
                ax.text(
                    W / 2, ybot + 4.2, r["note"], fontsize=10, color=BLUE, ha="center", va="center"
                )
                ystart = ybot + 7.4
                for x2 in xs2:
                    _arrow(
                        ax,
                        W / 2 + (x2 + bw / 2 - W / 2) * 0.35,
                        ystart,
                        x2 + bw / 2,
                        layout[i + 1] - 0.4,
                        BLUE,
                        1.5,
                    )
            else:
                for j, x2 in enumerate(xs2):
                    if j < k:
                        _arrow(
                            ax,
                            xs[j] + bw / 2,
                            ybot + 0.4,
                            x2 + bw / 2,
                            layout[i + 1] - 0.4,
                            INK,
                            1.5,
                        )
    return fig


def _tree(plt: Any, sc: Any, title: Any) -> Any:
    nodes = sc["nodes"]
    by_id = {str(n["id"]): n for n in nodes}
    kids: dict[str, Any] = {}
    for n in nodes:
        if n.get("parent"):
            kids.setdefault(str(n["parent"]), []).append(str(n["id"]))
    depth = _depths(nodes)
    root = next(str(n["id"]) for n in nodes if not n.get("parent"))
    pos, leaf = {}, [0]

    def place(i: Any) -> Any:
        if i not in kids:
            pos[i] = float(leaf[0])
            leaf[0] += 1
        else:
            for c in kids[i]:
                place(c)
            pos[i] = float(np.mean([pos[c] for c in kids[i]]))

    place(root)
    levels = max(depth.values()) + 1
    # the picture grows with its labels: four-line matrix labels in a fixed 6.4 x 0.62 grid sat on each
    # other (oliy_matematika_tv 2746584)
    lines = max(_wrap(n["label"], 14).count("\n") + 1 for n in nodes)
    row = max(0.62, 0.21 * lines + 0.3)  # inches per leaf: the wrapped label and its padding
    fig, ax = plt.subplots(
        figsize=(max(6.4, 2.3 * levels), max(2.2, row * leaf[0] + (0.5 if title else 0.1))),
        dpi=200,
    )
    xs: Callable[[Any], float] = lambda i: (
        depth[i] * (100.0 / max(levels - 1, 1)) * (0.82 if levels > 1 else 0)
    )
    ax.set_xlim(-8, 108)
    ax.set_ylim(leaf[0] - 0.4 + (0.5 if title else 0), -0.8)
    ax.axis("off")
    if title:
        ax.text(50, -0.55, title, fontsize=11, color=INK, ha="center", va="center")
    for i, n in by_id.items():
        c = ROLE[n["role"]]
        if n.get("parent"):
            p = str(n["parent"])
            x0, y0, x1, y1 = xs(p) + 4, pos[p], xs(i) - 4, pos[i]
            ax.plot([x0, x1], [y0, y1], color=INK, lw=1.5, zorder=1)
            if n.get("edge"):
                ax.text(
                    (x0 + x1) / 2,
                    (y0 + y1) / 2 - 0.16,
                    _wrap(n["edge"], 10),
                    fontsize=9.5,
                    color=BLUE,
                    ha="center",
                    va="bottom",
                )
    for i, n in by_id.items():
        c = ROLE[n["role"]]
        ax.text(
            xs(i),
            pos[i],
            _wrap(n["label"], 14),
            fontsize=11,
            color=c,
            ha="center",
            va="center",
            zorder=3,
            bbox={"boxstyle": "round,pad=0.3", "fc": "white", "ec": c, "lw": 1.5},
        )
    return fig


def _sets(plt: Any, sc: Any, title: Any) -> Any:
    from matplotlib.patches import Circle, Rectangle

    names = sc["sets"]["names"]
    n = len(names)
    fig, ax = plt.subplots(figsize=(5.6, 4.2 if n == 3 else 3.2), dpi=200)
    if n == 2:
        centres, r = [(-0.6, 0.0), (0.6, 0.0)], 1.05
        spots: dict[str, tuple[float, float]] = {"A": (-1.25, 0), "B": (1.25, 0), "AB": (0, 0)}
        label_at = [(-1.55, 1.15), (1.55, 1.15)]
        box = (-2.4, -1.5, 4.8, 3.0)
    else:
        centres, r = [(-0.55, 0.45), (0.55, 0.45), (0.0, -0.5)], 1.05
        spots = {
            "A": (-1.05, 0.75),
            "B": (1.05, 0.75),
            "C": (0, -1.15),
            "AB": (0, 0.85),
            "AC": (-0.62, -0.18),
            "BC": (0.62, -0.18),
            "ABC": (0, 0.12),
        }
        label_at = [(-1.75, 1.35), (1.75, 1.35), (1.3, -1.55)]
        box = (-2.5, -2.0, 5.0, 4.0)
    ax.add_patch(Rectangle(box[:2], box[2], box[3], fill=False, ec=INK, lw=1.4))
    for k, (cx, cy) in enumerate(centres):
        ax.add_patch(Circle((cx, cy), r, fill=False, ec=(BLUE, RED, INK)[k], lw=1.8))
        ax.text(
            *label_at[k],
            names[k],
            fontsize=13,
            color=(BLUE, RED, INK)[k],
            ha="center",
            va="center",
            fontweight="bold",
        )
    for reg in sc["sets"].get("regions") or []:
        key = reg["in"]
        at = spots.get(key, (box[0] + 0.3, box[1] + 0.3) if key == "none" else None)
        if at:
            ax.text(
                *at,
                reg["text"],
                fontsize=11,
                color=INK,
                ha="left" if key == "none" else "center",
                va="bottom" if key == "none" else "center",
            )
    ax.set_xlim(box[0] - 0.1, box[0] + box[2] + 0.1)
    ax.set_ylim(box[1] - 0.1, box[1] + box[3] + 0.1)
    ax.set_aspect("equal")
    ax.axis("off")
    if title:
        ax.set_title(title, fontsize=11, color=INK)
    return fig


def _numline(plt: Any, sc: Any, title: Any) -> Any:
    ln = sc["line"]
    x0, x1 = float(ln["x_min"]), float(ln["x_max"])
    pad = (x1 - x0) * 0.08
    fig, ax = plt.subplots(figsize=(6.4, 1.9 + 0.35 * len(ln.get("spans") or [])), dpi=200)
    ax.set_xlim(x0 - pad, x1 + pad)
    top = 0.6 + 0.9 * len(ln.get("spans") or [])
    ax.set_ylim(-0.9, top + 0.7)
    ax.axis("off")
    ax.annotate(
        "",
        (x1 + pad * 0.95, 0),
        (x0 - pad * 0.95, 0),
        arrowprops={"arrowstyle": "-|>", "color": INK, "lw": 1.8},
    )
    for t in ln.get("ticks") or []:
        ax.plot([t, t], [-0.12, 0.12], color=INK, lw=1.4)
        ax.text(t, -0.42, f"{t:g}", fontsize=10, color=INK, ha="center", va="center")
    for k, s in enumerate(ln.get("spans") or [], 1):
        y = 0.55 + 0.9 * (k - 1)
        a = x0 - pad * 0.9 if s.get("a_inf") else float(s["a"])
        b = x1 + pad * 0.9 if s.get("b_inf") else float(s["b"])
        col = (RED, BLUE, INK)[(k - 1) % 3]
        ax.plot([a, b], [y, y], color=col, lw=4, solid_capstyle="butt", alpha=0.85)
        for end, inf, opn in (
            (a, s.get("a_inf"), s.get("open_a")),
            (b, s.get("b_inf"), s.get("open_b")),
        ):
            if not inf:
                ax.plot([end, end], [0, y], color=col, lw=1.0, ls=(0, (3, 3)))
                ax.plot(end, y, "o", ms=8, mfc="white" if opn else col, mec=col, mew=1.8, zorder=4)
        if s.get("label"):
            ax.text(
                (a + b) / 2, y + 0.3, s["label"], fontsize=10.5, color=col, ha="center", va="bottom"
            )
    for p in ln.get("points") or []:
        ax.plot(
            p["x"], 0, "o", ms=8, mfc="white" if p.get("open") else INK, mec=INK, mew=1.8, zorder=4
        )
        if p.get("label"):
            ax.text(p["x"], 0.32, p["label"], fontsize=11, color=INK, ha="center", va="bottom")
    if title:
        ax.text((x0 + x1) / 2, top + 0.55, title, fontsize=11, color=INK, ha="center", va="center")
    return fig


def _vessels(plt: Any, sc: Any, title: Any) -> Any:
    """Flasks in a row: the contents as a label in the liquid, the amount under the flask, what is added on the arrow
    into a flask (from the flask before it, or from above for the first) and a leaving gas as an arrow up."""
    from matplotlib.patches import Rectangle

    vs = sc["vessels"]
    k = len(vs)
    W, bw, bh = 100.0, 22.0, 26.0
    gap = (W - k * bw) / max(k, 1)
    top_room = 14.0 if any(v.get("gas") for v in vs) or vs[0].get("adds") else 4.0
    y_top = (6.0 if title else 1.0) + top_room  # the mouth of the flasks
    total = y_top + bh + 12.0
    fig, ax = plt.subplots(figsize=(6.4, max(2.4, 6.4 * total / W)), dpi=200)
    ax.set_xlim(0, W)
    ax.set_ylim(total, 0)
    ax.axis("off")
    if title:
        ax.text(W / 2, 1.6, title, fontsize=11, color=INK, ha="center", va="center")
    xs = [gap / 2 + i * (bw + gap) for i in range(k)]
    yb = y_top + bh
    for i, (x, v) in enumerate(zip(xs, vs)):
        c = ROLE[v["role"]]
        ax.add_patch(
            Rectangle(
                (x + 1.0, yb - bh * 0.55),
                bw - 2.0,
                bh * 0.55 - 0.6,
                fc=BLUE,
                alpha=0.18,
                ec="none",
                zorder=1,
            )
        )
        ax.plot(
            [x - 1.2, x, x, x + bw, x + bw, x + bw + 1.2],
            [y_top, y_top + 1.2, yb, yb, y_top + 1.2, y_top],
            color=INK,
            lw=2.0,
            solid_joinstyle="round",
            zorder=2,
        )
        ax.text(
            x + bw / 2,
            yb - bh * 0.28,
            _wrap(v["label"], 13),
            fontsize=8.5,
            color=INK,
            ha="center",
            va="center",
            zorder=3,
        )
        if v.get("amount"):
            ax.text(
                x + bw / 2,
                yb + 5.0,
                v["amount"],
                fontsize=12,
                color=c,
                ha="center",
                va="center",
                fontweight="bold",
            )
        if v.get("gas"):
            _arrow(ax, x + bw / 2, y_top - 1.0, x + bw / 2, y_top - top_room + 5.0, c, 1.8)
            ax.text(
                x + bw / 2 + 2.0,
                y_top - top_room + 3.0,
                v["gas"],
                fontsize=10,
                color=c,
                ha="left",
                va="center",
                fontweight="bold",
            )
        if v.get("adds"):
            if i == 0:  # poured in from above
                xa = x + bw * 0.22
                _arrow(ax, xa, y_top - top_room + 4.0, xa, y_top + 3.0, INK, 1.6)
                ax.text(
                    xa - 1.5,
                    y_top - top_room + 3.0,
                    v["adds"],
                    fontsize=8.5,
                    color=INK,
                    ha="right",
                    va="center",
                )
            else:
                xa, xb = xs[i - 1] + bw + 1.5, x - 1.5
                _arrow(ax, xa, yb - bh / 2, xb, yb - bh / 2, INK, 1.8)
                ax.text(
                    (xa + xb) / 2,
                    yb - bh / 2 - 3.0,
                    _wrap(v["adds"], 11),
                    fontsize=8.5,
                    color=INK,
                    ha="center",
                    va="bottom",
                )
        elif i > 0:
            _arrow(ax, xs[i - 1] + bw + 1.5, yb - bh / 2, x - 1.5, yb - bh / 2, INK, 1.8)
    return fig
