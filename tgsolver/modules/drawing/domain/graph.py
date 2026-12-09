"""Function graphs for the figure spec.

Expressions come from the model, so they are never passed to eval(): they are parsed with
`ast` and only arithmetic on `x`, a few constants and a fixed list of functions is allowed.
"""

import ast
import math
from collections.abc import Callable, Mapping
from typing import Any, cast

import numpy as np

from tgsolver import labels as paper

MAX_EXPR_LEN = 120
MAX_FUNCTIONS, MAX_MARKS, MAX_LINES, MAX_FILLS, MAX_CURVES = 6, 20, 8, 4, 6
COLORS = ["#C00000", "#2E75B6", "#2E7D32", "#7B3FA0", "#D98200", "#00838F"]
INK = "#1F3864"

FUNCS: dict[str, Callable[[Any], Any]] = {
    "sin": np.sin,
    "cos": np.cos,
    "tan": np.tan,
    "tg": np.tan,
    "cot": lambda v: 1 / np.tan(v),
    "ctg": lambda v: 1 / np.tan(v),
    "asin": np.arcsin,
    "acos": np.arccos,
    "atan": np.arctan,
    "arcsin": np.arcsin,
    "arccos": np.arccos,
    "arctan": np.arctan,
    "arctg": np.arctan,
    "sinh": np.sinh,
    "cosh": np.cosh,
    "tanh": np.tanh,
    "sqrt": np.sqrt,
    "cbrt": np.cbrt,
    "abs": np.abs,
    "exp": np.exp,
    "ln": np.log,
    "log": np.log,
    "lg": np.log10,
    "log10": np.log10,
    "log2": np.log2,
    "sign": np.sign,
    "floor": np.floor,
    "ceil": np.ceil,
}
CONSTS = {"pi": math.pi, "e": math.e}
BINOPS = {
    ast.Add: np.add,
    ast.Sub: np.subtract,
    ast.Mult: np.multiply,
    ast.Div: np.divide,
    ast.Pow: np.power,
}

GRAPH_SCHEMA = {
    "type": "object",
    "required": [
        "functions",
        "curves",
        "x_min",
        "x_max",
        "y_min",
        "y_max",
        "equal",
        "marks",
        "lines",
        "fills",
    ],
    "properties": {
        "curves": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "kind",
                    "x_expr",
                    "y_expr",
                    "r_expr",
                    "t_min",
                    "t_max",
                    "label",
                    "dashed",
                    "fill",
                ],
                "properties": {
                    "kind": {"type": "string", "enum": ["parametric", "polar"]},
                    "x_expr": {"type": "string"},
                    "y_expr": {"type": "string"},
                    "r_expr": {"type": "string"},
                    "t_min": {"type": "number"},
                    "t_max": {"type": "number"},
                    "label": {"type": "string"},
                    "dashed": {"type": "boolean"},
                    "fill": {"type": "boolean"},
                },
            },
        },
        "functions": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["expr", "label", "x_min", "x_max", "dashed"],
                "properties": {
                    "expr": {"type": "string"},
                    "label": {"type": "string"},
                    "x_min": {"type": "number"},
                    "x_max": {"type": "number"},
                    "dashed": {"type": "boolean"},
                },
            },
        },
        "x_min": {"type": "number"},
        "x_max": {"type": "number"},
        "y_min": {"type": "number"},
        "y_max": {"type": "number"},
        "equal": {"type": "boolean"},
        "marks": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["x", "y", "label", "open"],
                "properties": {
                    "x": {"type": "number"},
                    "y": {"type": "number"},
                    "label": {"type": "string"},
                    "open": {"type": "boolean"},
                },
            },
        },
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["axis", "value", "label"],
                "properties": {
                    "axis": {"type": "string", "enum": ["x", "y"]},
                    "value": {"type": "number"},
                    "label": {"type": "string"},
                },
            },
        },
        "fills": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["function", "to_function", "x_from", "x_to"],
                "properties": {
                    "function": {"type": "integer"},
                    "to_function": {"type": "integer"},
                    "x_from": {"type": "number"},
                    "x_to": {"type": "number"},
                },
            },
        },
    },
}


class GraphError(ValueError):
    pass


def compile_expr(expr: str, var: str = "x") -> Callable[[Any], Any]:
    """Turn 'x**2 - 4*x + 3' into a function of a numpy array. Raises GraphError on anything else.
    `var` is the one variable name the expression may use."""
    if not isinstance(expr, str) or not expr.strip() or len(expr) > MAX_EXPR_LEN:
        raise GraphError("expression missing or too long")
    try:
        tree = ast.parse(expr.replace("^", "**"), mode="eval")
    except SyntaxError as e:
        raise GraphError(f"cannot parse {expr!r}: {e.msg}") from None

    def build(node: ast.AST) -> Callable[[Any], Any]:
        if isinstance(node, ast.Expression):
            return build(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = np.float64(
                cast(Any, node.value)
            )  # floats: 9**9**9 overflows to inf, never a huge int
            return lambda x: value
        if isinstance(node, ast.Name):
            if node.id == var:
                return lambda x: x
            if node.id in CONSTS:
                value = np.float64(CONSTS[node.id])
                return lambda x: value
            raise GraphError(f"unknown name: {node.id}")
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            inner, sign = build(node.operand), (-1.0 if isinstance(node.op, ast.USub) else 1.0)
            return lambda x: sign * inner(x)
        if isinstance(node, ast.BinOp) and type(node.op) in BINOPS:
            op, left, right = BINOPS[type(node.op)], build(node.left), build(node.right)
            return lambda x: op(left(x), right(x))
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in FUNCS
            and len(node.args) == 1
            and not node.keywords
        ):
            fn, arg = FUNCS[node.func.id], build(node.args[0])
            return lambda x: fn(arg(x))
        raise GraphError(f"not allowed in an expression: {type(node).__name__}")

    f = build(tree)

    def evaluate(x: Any) -> Any:
        with np.errstate(all="ignore"):
            y = np.asarray(f(np.asarray(x, dtype=np.float64)), dtype=np.float64)
        return np.broadcast_to(y, np.shape(x)).copy()

    return evaluate


def label_anchor(normal: Any) -> tuple[str, str]:
    """Text alignment that keeps a label wholly on the side its offset points to, so a long
    label never runs back across the line it describes."""
    ha = "left" if normal[0] > 0.35 else "right" if normal[0] < -0.35 else "center"
    va = "bottom" if normal[1] > 0.35 else "top" if normal[1] < -0.35 else "center"
    return ha, va


def draw_segment(
    ax: Any,
    a: Any,
    b: Any,
    seg: dict[str, Any],
    centre: Any = None,
    labels: list[dict[str, Any]] | None = None,
) -> None:
    """One segment between 2D points: solid or dashed, optionally a vector with an arrowhead
    at `b`, optionally labelled beside its midpoint (on the side away from `centre`). With a
    `labels` list the label is not drawn but added to it, for a later collision-free layout."""
    a, b = np.asarray(a, float)[:2], np.asarray(b, float)[:2]
    dashed = bool(seg.get("dashed"))
    lw, ls = (1.2, (0, (5, 4))) if dashed else (1.8, "-")
    if seg.get("arrow"):
        ax.plot([a[0], b[0]], [a[1], b[1]], alpha=0)  # annotations do not extend the axis limits
        ax.annotate(
            "",
            xy=b,
            xytext=a,
            zorder=4,
            arrowprops={
                "arrowstyle": "-|>",
                "color": INK,
                "lw": lw,
                "linestyle": ls,
                "shrinkA": 0,
                "shrinkB": seg.get("shrink", 0),
                "mutation_scale": 17,
            },
        )
    else:
        ax.plot([a[0], b[0]], [a[1], b[1]], color=INK, lw=lw, ls=ls, solid_capstyle="round")
    if seg.get("label"):
        mid, d = (a + b) / 2, b - a
        normal = np.array([-d[1], d[0]]) / (np.linalg.norm(d) or 1)
        if centre is not None and normal @ (mid - np.asarray(centre)[:2]) < 0:
            normal = -normal
        if labels is not None:
            labels.append(
                {
                    "text": seg["label"],
                    "at": mid,
                    "prefer": normal,
                    "size": 11,
                    "color": "#C00000",
                    "weight": "normal",
                    "box": True,
                    "along": d,
                }
            )
            return
        ha, va = label_anchor(normal)
        ax.annotate(
            seg["label"],
            mid,
            textcoords="offset points",
            xytext=normal * 6,
            fontsize=11,
            ha=ha,
            va=va,
            color="#C00000",
            zorder=6,
            bbox={"boxstyle": "round,pad=0.12", "fc": "white", "ec": "none", "alpha": 0.75},
        )


def _num(v: Any, what: str, limit: float = 1e6) -> float:
    if (
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or not math.isfinite(v)
        or abs(v) > limit
    ):
        raise GraphError(f"bad number in {what}: {v!r}")
    return float(v)


def validate(g: dict[str, Any]) -> list[Callable[[Any], Any]]:
    """Return the compiled functions; raise GraphError when the graph cannot be drawn safely."""
    fns = g.get("functions") or []
    if len(fns) > MAX_FUNCTIONS:  # none is fine: a bare coordinate plane
        raise GraphError(f"at most {MAX_FUNCTIONS} functions")
    if (
        len(g.get("marks") or []) > MAX_MARKS
        or len(g.get("lines") or []) > MAX_LINES
        or len(g.get("fills") or []) > MAX_FILLS
    ):
        raise GraphError("too many graph elements")
    curves = compile_curves(g)
    x0, x1 = _num(g.get("x_min"), "x_min"), _num(g.get("x_max"), "x_max")
    if not x1 - x0 > 1e-9 and (fns or not curves):  # only curves can size the picture themselves
        raise GraphError("x_min must be less than x_max")
    _num(g.get("y_min"), "y_min"), _num(g.get("y_max"), "y_max")
    compiled = []
    for f in fns:
        if len(str(f.get("label", ""))) > 40:
            raise GraphError("function label too long")
        _num(f.get("x_min"), "function x_min"), _num(f.get("x_max"), "function x_max")
        compiled.append(compile_expr(f.get("expr")))
    for m in g.get("marks") or []:
        _num(m.get("x"), "mark"), _num(m.get("y"), "mark")
        if len(str(m.get("label", ""))) > 24:
            raise GraphError("mark label too long")
        if not isinstance(m.get("open", False), bool):
            raise GraphError("mark `open` must be true or false")
    for ln in g.get("lines") or []:
        if ln.get("axis") not in ("x", "y"):
            raise GraphError("line axis must be x or y")
        _num(ln.get("value"), "line")
    for fl in g.get("fills") or []:
        if not isinstance(fl.get("function"), int) or not 0 <= fl["function"] < len(fns):
            raise GraphError("fill refers to unknown function")
        other = fl.get("to_function", -1)  # -1: fill down (or up) to the x-axis
        if (
            isinstance(other, bool)
            or not isinstance(other, int)
            or not -1 <= other < len(fns)
            or other == fl["function"]
        ):
            raise GraphError("fill needs a different second function, or -1 for the x-axis")
        _num(fl.get("x_from"), "fill"), _num(fl.get("x_to"), "fill")
    return compiled


def _parametric(
    fx: Callable[[Any], Any], fy: Callable[[Any], Any]
) -> Callable[[Any], tuple[Any, Any]]:
    return lambda t: (fx(t), fy(t))


def _polar(fr: Callable[[Any], Any]) -> Callable[[Any], tuple[Any, Any]]:
    return lambda t: (fr(t) * np.cos(t), fr(t) * np.sin(t))


def compile_curves(
    g: dict[str, Any],
) -> list[tuple[dict[str, Any], Callable[[Any], tuple[Any, Any]]]]:
    """Curves given by a parameter: [(spec, function t -> (x, y))]. In a polar curve t is the angle."""
    curves = g.get("curves") or []
    if len(curves) > MAX_CURVES:
        raise GraphError(f"at most {MAX_CURVES} curves")
    out = []
    for c in curves:
        if not _num(c.get("t_max"), "t_max") - _num(c.get("t_min"), "t_min") > 1e-9:
            raise GraphError("t_min must be less than t_max")
        if len(str(c.get("label", ""))) > 40:
            raise GraphError("curve label too long")
        if c.get("kind") == "parametric":
            fx, fy = compile_expr(c.get("x_expr"), "t"), compile_expr(c.get("y_expr"), "t")
            out.append((c, _parametric(fx, fy)))
        elif c.get("kind") == "polar":
            fr = compile_expr(c.get("r_expr"), "t")
            out.append((c, _polar(fr)))
        else:
            raise GraphError(f"curve kind must be parametric or polar: {c.get('kind')!r}")
    return out


def sample_curve(curve: dict[str, Any], fn: Callable[[Any], Any], n: int = 2401) -> tuple[Any, Any]:
    """Points of a parametric or polar curve, with gaps (nan) where it is undefined or runs off."""
    t = np.linspace(curve["t_min"], curve["t_max"], n)
    x, y = (np.array(v, dtype=np.float64) for v in fn(t))
    bad = ~(np.isfinite(x) & np.isfinite(y))
    x[bad] = y[bad] = np.nan
    if (~bad).sum() < 2:
        raise GraphError(f"curve has no finite points: {curve.get('label') or curve.get('kind')}")
    lo, hi = np.nanpercentile(np.c_[x, y], [5, 95], axis=0)
    span = max(float((hi - lo).max()), 1e-9)  # size of the bulk of the curve
    far = (np.abs(x - (lo[0] + hi[0]) / 2) > 25 * span) | (
        np.abs(y - (lo[1] + hi[1]) / 2) > 25 * span
    )
    x[far] = y[far] = np.nan
    jump = np.hypot(np.diff(x), np.diff(y)) > 2 * span  # a branch change, not a real stroke
    x[1:][jump] = y[1:][jump] = np.nan
    return x, y


def sample(
    fn: Callable[[Any], Any], x0: float, x1: float, y_span: float | None = None, n: int = 1601
) -> tuple[Any, Any]:
    """Sample a function; break the curve at poles and jumps so they are not joined by a line."""
    x = np.linspace(x0, x1, n)
    y = fn(x)
    y[~np.isfinite(y)] = np.nan
    # a lone sample far from both neighbours, which agree with each other, is rounding at a removable singularity:
    # (1 - cos 6x)/(x sin 3x) gave 0 at x ~ 1e-16 and drew a stroke down to the axis (Milliy_Sertifikat_BMBA 1033284)
    span = y_span or (float(np.nanmax(y) - np.nanmin(y)) if np.isfinite(y).any() else 0.0)
    if span > 0 and len(y) > 2:
        a, b, c = y[:-2], y[1:-1], y[2:]
        with np.errstate(invalid="ignore"):
            lone = (
                (np.abs(b - a) > 0.1 * span)
                & (np.abs(b - c) > 0.1 * span)
                & (np.abs(a - c) < 0.01 * span)
            )
        y[1:-1][lone] = np.nan
    if y_span:
        y[np.abs(y) > 50 * y_span] = np.nan
        jump = np.abs(np.diff(y)) > 2 * y_span
        y[1:][jump] = np.nan
    return x, y


def fill_region(
    fns: list[Callable[[Any], Any]],
    fill: dict[str, Any],
    a: float,
    b: float,
    y_span: float | None = None,
    n: int = 400,
) -> tuple[Any, Any, Any]:
    """x, upper/lower curve and the curve (or axis) it is filled against, for one shaded region."""
    x, y = sample(fns[fill["function"]], a, b, y_span, n)
    other = fill.get("to_function", -1)
    base = np.zeros_like(x) if other < 0 else sample(fns[other], a, b, y_span, n)[1]
    return x, y, base


def render(spec: dict[str, Any], P: Mapping[str, Any], out_path: Any) -> str:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    g = spec["graph"]
    fns = validate(g)
    curves = [(c, sample_curve(c, fn)) for c, fn in compile_curves(g)]
    extra_x = [np.array([p[0] for p in P.values()] + [m["x"] for m in g.get("marks") or []])]
    extra_y = [np.array([p[1] for p in P.values()] + [m["y"] for m in g.get("marks") or []])]
    x0, x1 = float(g["x_min"]), float(g["x_max"])
    y0, y1 = float(g["y_min"]), float(g["y_max"])
    if not x1 - x0 > 1e-9:  # automatic horizontal range, from the curves
        xs = np.concatenate([xy[0] for _, xy in curves] + extra_x)
        xs = xs[np.isfinite(xs)]
        pad = max(0.1 * np.ptp(xs), 0.5)
        x0, x1 = min(xs.min() - pad, -0.3 * pad), max(xs.max() + pad, 0.3 * pad)
    for f, fn in zip(g["functions"], fns):
        if not np.isfinite(sample(fn, x0, x1)[1]).any():
            raise GraphError(f"function has no finite values on the interval: {f['expr']}")
    if not y1 - y0 > 1e-9:  # automatic vertical range
        ys = np.concatenate(
            [sample(fn, x0, x1)[1] for fn in fns] + [xy[1] for _, xy in curves] + extra_y
        )
        ys = ys[np.isfinite(ys)]
        if not len(ys):
            raise GraphError("nothing to show: no finite function values, points or marks")
        lo, hi = np.percentile(ys, [3, 97])
        pad = max(0.12 * (hi - lo), 0.5)
        y0, y1 = min(lo - pad, 0 - 0.3 * pad), max(hi + pad, 0 + 0.3 * pad)
    span = y1 - y0

    fig, ax = plt.subplots(figsize=(6, 5.4), dpi=200)
    for fl in g.get("fills") or []:
        a, b = sorted((fl["x_from"], fl["x_to"]))
        x, y, base = fill_region(fns, fl, max(a, x0), min(b, x1), span)
        ax.fill_between(x, base, y, color=COLORS[fl["function"] % len(COLORS)], alpha=0.18, lw=0)
    for i, (f, fn) in enumerate(zip(g["functions"], fns)):
        a, b = (f["x_min"], f["x_max"]) if f["x_max"] - f["x_min"] > 1e-9 else (x0, x1)
        x, y = sample(fn, max(a, x0), min(b, x1), span)
        ax.plot(
            x,
            y,
            color=COLORS[i % len(COLORS)],
            lw=2,
            ls=(0, (5, 3)) if f.get("dashed") else "-",
            label=f.get("label") or None,
        )
    for i, (c, (x, y)) in enumerate(curves, len(fns)):
        color = COLORS[i % len(COLORS)]
        if c.get("fill"):
            ok = np.isfinite(x)
            ax.fill(x[ok], y[ok], color=color, alpha=0.18, lw=0)
        ax.plot(
            x,
            y,
            color=color,
            lw=2,
            ls=(0, (5, 3)) if c.get("dashed") else "-",
            label=c.get("label") or None,
        )
    for ln in g.get("lines") or []:
        draw = ax.axvline if ln["axis"] == "x" else ax.axhline
        draw(ln["value"], color="#555555", lw=1.1, ls=(0, (4, 3)))
        if ln.get("label"):
            pos = (ln["value"], y1) if ln["axis"] == "x" else (x1, ln["value"])
            ax.annotate(
                ln["label"],
                pos,
                textcoords="offset points",
                xytext=(4, -12) if ln["axis"] == "x" else (-4, 5),
                fontsize=10,
                color="#555555",
                ha="left" if ln["axis"] == "x" else "right",
            )
    for s in spec.get("segments") or []:
        draw_segment(ax, P[s["a"]], P[s["b"]], s)
    for m in g.get("marks") or []:
        # an open circle: a point the function does not reach (a limit, a hole, an excluded end)
        ax.plot(
            m["x"],
            m["y"],
            "o",
            ms=6.5 if m.get("open") else 5.5,
            color=INK,
            zorder=5,
            mfc="white" if m.get("open") else INK,
            mew=1.6,
        )
        if m.get("label"):
            ax.annotate(
                m["label"],
                (m["x"], m["y"]),
                textcoords="offset points",
                xytext=(7, 7),
                fontsize=10.5,
                color=INK,
                bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.8},
            )
    for p in spec.get("points") or []:
        if p.get("show", True):
            ax.plot(p["x"], p["y"], "o", ms=5.5, color=INK, zorder=5)
            # names go up-left, mark labels up-right, so "A" and "(3; 2)" at one point do not collide
            ax.annotate(
                p["name"],
                (p["x"], p["y"]),
                textcoords="offset points",
                xytext=(-7, 7),
                fontsize=12,
                fontweight="bold",
                color=INK,
                ha="right",
                zorder=6,
            )

    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    if g.get("equal") or any(
        c["kind"] == "polar" for c, _ in curves
    ):  # polar shapes need true proportions
        ax.set_aspect("equal", adjustable="box")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_position(("data", min(max(0, x0), x1)))
    ax.spines["bottom"].set_position(("data", min(max(0, y0), y1)))
    for side in ("left", "bottom"):
        ax.spines[side].set_color(INK)
        ax.spines[side].set_linewidth(1.2)
    ax.plot(
        1,
        min(max(0, y0), y1),
        ">",
        transform=ax.get_yaxis_transform(),
        color=INK,
        clip_on=False,
        ms=6,
    )
    ax.plot(
        min(max(0, x0), x1),
        1,
        "^",
        transform=ax.get_xaxis_transform(),
        color=INK,
        clip_on=False,
        ms=6,
    )
    ax.annotate(
        "x",
        (1, min(max(0, y0), y1)),
        xycoords=ax.get_yaxis_transform(),
        textcoords="offset points",
        xytext=(4, 8),
        fontsize=12,
        color=INK,
        style="italic",
    )
    ax.annotate(
        "y",
        (min(max(0, x0), x1), 1),
        xycoords=ax.get_xaxis_transform(),
        textcoords="offset points",
        xytext=(8, 0),
        fontsize=12,
        color=INK,
        style="italic",
    )
    ax.grid(color="#D9D9D9", lw=0.6)
    ax.tick_params(colors=INK, labelsize=9)
    if any(f.get("label") for f in list(g["functions"]) + [c for c, _ in curves]):
        # under the plot, never over the axes and their numbers
        ax.legend(
            loc="upper center", bbox_to_anchor=(0.5, -0.07), ncol=3, fontsize=10, frameon=False
        )
    if spec.get("title"):
        ax.set_title(spec["title"], fontsize=11, color=INK, wrap=True, pad=14)
    fig.savefig(out_path, bbox_inches="tight", **paper.save_kwargs())
    plt.close(fig)
    return "graph"
