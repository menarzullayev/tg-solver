"""Render a geometry figure from a declarative spec (never from model-written code).

The model returns points, segments, circles and shaded faces with exact coordinates. This
module validates the spec and draws it. For 3D figures the view is either fitted to the
positions the same points have in the task's own picture (so the drawing looks like the
book's), or chosen automatically so that no points or edges overlap.
"""

import math
from typing import Any

import numpy as np

from tgsolver import flow, labels, plan
from tgsolver.modules.drawing.domain import graph, scheme

MAX_POINTS, MAX_SEGMENTS, MAX_CIRCLES, MAX_FACES, MAX_SURFACES = 40, 80, 10, 12, 6
MAX_ANGLES = 12
INK, RED, BLUE = "#1F3864", "#C00000", "#2E75B6"

FIGURE_SCHEMA = {
    "type": "object",
    "required": [
        "needed",
        "title",
        "points",
        "segments",
        "circles",
        "faces",
        "surfaces",
        "angles",
        "graph",
        "flow",
        "plan",
        "scheme",
        "source_image",
        "source_points",
    ],
    "properties": {
        "needed": {"type": "boolean"},
        "title": {"type": "string"},
        "points": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "x", "y", "z", "show"],
                "properties": {
                    "name": {"type": "string"},
                    "x": {"type": "number"},
                    "y": {"type": "number"},
                    "z": {"type": "number"},
                    "show": {"type": "boolean"},
                },
            },
        },
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["a", "b", "dashed", "arrow", "label"],
                "properties": {
                    "a": {"type": "string"},
                    "b": {"type": "string"},
                    "dashed": {"type": "boolean"},
                    "arrow": {"type": "boolean"},
                    "label": {"type": "string"},
                },
            },
        },
        "circles": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["center", "radius", "normal", "dashed", "sphere"],
                "properties": {
                    "center": {"type": "string"},
                    "radius": {"type": "number"},
                    "normal": {"type": "array", "items": {"type": "number"}},
                    "dashed": {"type": "boolean"},
                    "sphere": {"type": "boolean"},
                },
            },
        },
        "faces": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
        "surfaces": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["from", "to"],
                "properties": {"from": {"type": "string"}, "to": {"type": "string"}},
            },
        },
        "angles": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["at", "from", "to", "label", "right"],
                "properties": {
                    "at": {"type": "string"},
                    "from": {"type": "string"},
                    "to": {"type": "string"},
                    "label": {"type": "string"},
                    "right": {"type": "boolean"},
                },
            },
        },
        "graph": graph.GRAPH_SCHEMA,
        "flow": flow.FLOW_SCHEMA,
        "plan": plan.PLAN_SCHEMA,
        "scheme": scheme.SCHEME_SCHEMA,
        "source_image": {"type": "integer"},
        "source_points": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "u", "v"],
                "properties": {
                    "name": {"type": "string"},
                    "u": {"type": "number"},
                    "v": {"type": "number"},
                },
            },
        },
    },
}


class FigureError(ValueError):
    pass


def _num(v: Any, what: Any) -> Any:
    if (
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or not math.isfinite(v)
        or abs(v) > 1e4
    ):
        raise FigureError(f"bad number in {what}: {v!r}")
    return float(v)


def validate(spec: dict[str, Any]) -> dict[str, Any]:
    """Return {name: xyz array}; raise FigureError when the spec cannot be drawn safely."""
    if plan.is_plan(spec):
        try:
            plan.validate(spec["plan"])
        except plan.PlanError as e:
            raise FigureError(str(e)) from None
        return {}
    if flow.is_flow(spec):
        try:
            flow.validate(spec["flow"])
        except flow.FlowError as e:
            raise FigureError(str(e)) from None
        return {}
    if scheme.is_scheme(spec):
        try:
            scheme.validate(spec["scheme"])
        except scheme.SchemeError as e:
            raise FigureError(str(e)) from None
        return {}
    pts = spec.get("points") or []
    if not (0 if is_graph(spec) else 2) <= len(pts) <= MAX_POINTS:
        raise FigureError(f"need 2..{MAX_POINTS} points, got {len(pts)}")
    if (
        len(spec.get("segments") or []) > MAX_SEGMENTS
        or len(spec.get("circles") or []) > MAX_CIRCLES
        or len(spec.get("faces") or []) > MAX_FACES
    ):
        raise FigureError("too many elements")
    P = {}
    for p in pts:
        name = str(p.get("name", ""))
        if not name or len(name) > 6 or name in P:
            raise FigureError(f"bad or duplicate point name: {name!r}")
        P[name] = np.array([_num(p.get(k), name) for k in "xyz"])
    for s in spec.get("segments") or []:
        if s.get("a") not in P or s.get("b") not in P or s["a"] == s["b"]:
            raise FigureError(f"segment refers to unknown point: {s.get('a')}-{s.get('b')}")
        if len(str(s.get("label", ""))) > 12:
            raise FigureError("segment label too long")
    for c in spec.get("circles") or []:
        if c.get("center") not in P:
            raise FigureError(f"circle centre unknown: {c.get('center')}")
        if _num(c.get("radius"), "radius") <= 0:
            raise FigureError("circle radius must be positive")
        n = c.get("normal") or []
        if len(n) != 3 or np.linalg.norm([_num(v, "normal") for v in n]) < 1e-9:
            raise FigureError("circle normal must be a non-zero 3-vector")
    for f in spec.get("faces") or []:
        if len(f) < 3 or any(n not in P for n in f):
            raise FigureError("face refers to unknown point")
    if len(spec.get("angles") or []) > MAX_ANGLES:
        raise FigureError("too many angles")
    for a in spec.get("angles") or []:
        names = (a.get("at"), a.get("from"), a.get("to"))
        if any(n not in P for n in names) or len(set(names)) != 3:
            raise FigureError(f"angle needs three different known points: {names}")
        if (
            min(np.linalg.norm(P[a["from"]] - P[a["at"]]), np.linalg.norm(P[a["to"]] - P[a["at"]]))
            < 1e-9
        ):
            raise FigureError("angle side has zero length")
        if len(str(a.get("label", ""))) > 8:
            raise FigureError("angle label too long")
    centres = {c["center"] for c in spec.get("circles") or []}
    if len(spec.get("surfaces") or []) > MAX_SURFACES:
        raise FigureError("too many surfaces")
    for sf in spec.get("surfaces") or []:
        if sf.get("from") not in centres:
            raise FigureError(f"surface must start at a circle centre: {sf.get('from')}")
        if sf.get("to") not in P or sf["to"] == sf["from"]:
            raise FigureError(f"surface ends at unknown point: {sf.get('to')}")
    if len(str(spec.get("title", ""))) > 90:
        raise FigureError("title too long")
    return P


def is_graph(spec: Any) -> bool:
    """Coordinate-plane mode: there are functions, or at least an x-range for bare axes."""
    g = spec.get("graph") or {}
    x0, x1 = g.get("x_min"), g.get("x_max")
    ranged = (
        all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (x0, x1))
        and float(x1 or 0) - float(x0 or 0) > 1e-9
    )
    return bool(g.get("functions")) or bool(g.get("curves")) or ranged


def angle_mark(P: Any, angle: Any, radius: Any) -> Any:
    """3D points of an angle mark at a vertex: an arc, or a small square for a right angle.
    Returns (outline points, label position)."""
    o = P[angle["at"]]
    a, b = P[angle["from"]] - o, P[angle["to"]] - o
    radius = min(radius, 0.4 * np.linalg.norm(a), 0.4 * np.linalg.norm(b))
    ea, eb = _unit(a), _unit(b)
    bisector = ea + eb
    bisector = _unit(bisector) if np.linalg.norm(bisector) > 1e-9 else ea
    if angle.get("right"):
        r = 0.6 * radius
        return np.array([o + r * ea, o + r * (ea + eb), o + r * eb]), o + 2.0 * radius * bisector
    theta = math.acos(float(np.clip(ea @ eb, -1, 1)))
    perp = eb - (eb @ ea) * ea
    perp = _unit(perp) if np.linalg.norm(perp) > 1e-9 else ea
    t = np.linspace(0, theta, 40)
    return o + radius * (
        np.outer(np.cos(t), ea) + np.outer(np.sin(t), perp)
    ), o + 1.75 * radius * bisector


def arc_on_page(o: Any, a: Any, b: Any, radius: Any) -> Any:
    """An angle arc drawn in the picture plane between the two drawn rays o->a and o->b (2D points).
    Drawn in space and projected, the arc of an angle whose plane is seen nearly edge-on became a
    loop beside the rays (oliy_matematika_tv 2745856). Returns (outline, label position)."""
    ea, eb = _unit(a - o), _unit(b - o)
    radius = min(radius, 0.4 * np.linalg.norm(a - o), 0.4 * np.linalg.norm(b - o))
    t0 = math.atan2(ea[1], ea[0])
    sweep = (math.atan2(eb[1], eb[0]) - t0 + math.pi) % (
        2 * math.pi
    ) - math.pi  # the smaller way round
    t = t0 + np.linspace(0, sweep, 40)
    mid = t0 + sweep / 2
    outline = o + radius * np.c_[np.cos(t), np.sin(t)]
    return outline, o + 1.75 * radius * np.array([math.cos(mid), math.sin(mid)])


def is_3d(spec: Any, P: Any) -> bool:
    if any(abs(p[2]) > 1e-9 for p in P.values()):
        return True
    return any(
        abs(c["normal"][0]) > 1e-9 or abs(c["normal"][1]) > 1e-9 for c in spec.get("circles") or []
    )


def _unit(v: Any) -> Any:
    return np.asarray(v, float) / np.linalg.norm(v)


def circle_points(
    center: Any, radius: Any, normal: Any, n: Any = 181, u: Any = None, flip: Any = False
) -> Any:
    """Points of a circle; `u` fixes the in-plane direction where the parameter starts."""
    normal = _unit(normal)
    if u is None:
        helper = np.array([1.0, 0, 0]) if abs(normal[0]) < 0.9 else np.array([0, 1.0, 0])
        u = _unit(np.cross(normal, helper))
    v = np.cross(normal, u) * (-1 if flip else 1)
    t = np.linspace(0, 2 * np.pi, n)
    return center + radius * (np.outer(np.cos(t), u) + np.outer(np.sin(t), v))


def lateral_surface(spec: Any, P: Any, surface: Any, n: Any = 181) -> Any:
    """Generators of the surface from one circle to another circle (cylinder, truncated
    cylinder, frustum) or to a single point (cone): two (n, 3) arrays of matching points."""
    circles = {c["center"]: c for c in spec["circles"]}
    c1 = circles[surface["from"]]
    c2 = circles.get(surface["to"])
    o1 = P[c1["center"]]
    if c2 is None:
        return circle_points(o1, c1["radius"], c1["normal"], n), np.tile(P[surface["to"]], (n, 1))
    o2 = P[c2["center"]]
    n1, n2 = _unit(c1["normal"]), _unit(c2["normal"])
    common = np.cross(n1, n2)  # direction shared by the two planes
    u = _unit(common) if np.linalg.norm(common) > 1e-9 else None
    a = circle_points(o1, c1["radius"], n1, n, u)
    if u is None:  # parallel planes: start where the first circle starts
        u = _unit(a[0] - o1)
    # of the two ways to run round the second circle, keep the one whose radii stay aligned
    # with the first circle's: that gives straight, untwisted generators
    options = [circle_points(o2, c2["radius"], n2, n, u, flip) for flip in (False, True)]
    b = max(options, key=lambda q: float(np.sum((q - o2) * (a - o1))))
    return a, b


def ortho_camera(az_deg: Any, el_deg: Any) -> Any:
    """3x2 matrix for an orthographic view: z is up, the eye is `el` degrees above the horizon."""
    az, el = math.radians(az_deg), math.radians(el_deg)
    right = np.array([-math.sin(az), math.cos(az), 0.0])
    up = np.array([-math.sin(el) * math.cos(az), -math.sin(el) * math.sin(az), math.cos(el)])
    return np.c_[right, up]


def view_score(cam: Any, P: Any, segments: Any) -> float:
    """Smallest gap between any two points, or a point and an edge it is not on (0..1 of size)."""
    names = list(P)
    Q = {n: P[n] @ cam for n in names}
    size = max(np.ptp([q[0] for q in Q.values()]), np.ptp([q[1] for q in Q.values()]), 1e-9)
    best = min(
        (np.linalg.norm(Q[a] - Q[b]) for i, a in enumerate(names) for b in names[i + 1 :]),
        default=size,
    )
    for a, b in segments:
        d = Q[b] - Q[a]
        L2 = d @ d
        for n in names:
            if n in (a, b) or L2 < 1e-12:
                continue
            t = min(1.0, max(0.0, (Q[n] - Q[a]) @ d / L2))
            best = min(best, np.linalg.norm(Q[n] - (Q[a] + t * d)))
    return float(best / size)


def auto_camera(P: Any, segments: Any) -> Any:
    views = [(az, el) for el in (15, 20, 25, 30, 35) for az in range(0, 360, 10)]
    return max(
        (ortho_camera(az, el) for az, el in views), key=lambda cam: view_score(cam, P, segments)
    )


def fitted_camera(P: Any, source_points: Any, image_size: Any) -> Any:
    """Affine camera that puts the model where the same points sit in the task's picture."""
    w, h = image_size
    rows, target = [], []
    for s in source_points:
        if s.get("name") in P and 0 <= s.get("u", -1) <= 1 and 0 <= s.get("v", -1) <= 1:
            rows.append(np.r_[P[s["name"]], 1.0])
            target.append([s["u"] * w, -s["v"] * h])  # image y grows downwards
    if len(rows) < 4 or np.linalg.matrix_rank(np.array(rows), tol=1e-6) < 4:
        return None
    sol, *_ = np.linalg.lstsq(np.array(rows), np.array(target), rcond=None)
    cam = sol[:3]
    if np.linalg.matrix_rank(cam, tol=1e-6 * max(w, h)) < 2:
        return None
    return cam


def render(spec: dict[str, Any], out_path: Any, image_size: Any = None) -> str:
    """Draw the figure to a PNG. Returns how the view was chosen: '2d', 'fitted' or 'auto'."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    P = validate(spec)
    if plan.is_plan(spec):
        return plan.render(spec, out_path)
    if flow.is_flow(spec):
        return flow.render(spec, out_path)
    if scheme.is_scheme(spec):
        return scheme.render(spec, out_path)
    if is_graph(spec):
        try:
            return graph.render(spec, P, out_path)
        except graph.GraphError as e:
            raise FigureError(str(e)) from None
    segments = [(s["a"], s["b"]) for s in spec.get("segments") or []]
    if not is_3d(spec, P):
        cam: Any
        cam, how = np.array([[1.0, 0], [0, 1.0], [0, 0]]), "2d"
    else:
        cam = fitted_camera(P, spec.get("source_points") or [], image_size) if image_size else None
        how = "fitted" if cam is not None else "auto"
        if cam is None:
            cam = auto_camera(P, segments)
    Q = {n: p @ cam for n, p in P.items()}
    centre = np.mean(list(Q.values()), axis=0)

    fig, ax = plt.subplots(figsize=(6, 6), dpi=200)
    for face in spec.get("faces") or []:
        poly = np.array([Q[n] for n in face])
        ax.fill(poly[:, 0], poly[:, 1], color=BLUE, alpha=0.10, lw=0)
    for sf in spec.get("surfaces") or []:
        a, b = (arr @ cam for arr in lateral_surface(spec, P, sf))
        for i in range(0, len(a) - 1, 3):
            quad = np.array([a[i], a[i + 3], b[i + 3], b[i]])
            ax.fill(quad[:, 0], quad[:, 1], color=BLUE, alpha=0.13, lw=0)
        for i in range(0, len(a) - 1, 15):
            ax.plot([a[i, 0], b[i, 0]], [a[i, 1], b[i, 1]], color=BLUE, lw=0.7, alpha=0.85)
    requests: list[Any] = []  # every label is placed at the end, clear of the others
    # several arrowheads at one point covered it and each other (oliy_matematika_tv 2746074): there
    # they stop a little short of the point
    heads: dict[Any, Any] = {}
    for s in spec.get("segments") or []:
        if s.get("arrow"):
            heads[s["b"]] = heads.get(s["b"], 0) + 1
    for s in spec.get("segments") or []:
        if s.get("arrow") and heads[s["b"]] > 1:
            s = dict(s, shrink=4)
        graph.draw_segment(ax, Q[s["a"]], Q[s["b"]], s, centre, labels=requests)
    for c in spec.get("circles") or []:
        if c.get("sphere"):
            # a ball: its outline is a circle on the page whatever the view, its equator a dashed ellipse
            # (a great circle drawn in space became a tilted ellipse, IDC_chat 165565)
            o, r = P[c["center"]] @ cam, c["radius"] * float(np.mean(np.linalg.norm(cam, axis=0)))
            t = np.linspace(0, 2 * np.pi, 181)
            ax.plot(o[0] + r * np.cos(t), o[1] + r * np.sin(t), color=RED, lw=1.5)
            q = circle_points(P[c["center"]], c["radius"], [0, 0, 1]) @ cam
            ax.plot(q[:, 0], q[:, 1], color=RED, lw=1.0, ls=(0, (5, 4)), alpha=0.8)
            continue
        q = circle_points(P[c["center"]], c["radius"], c["normal"]) @ cam
        ax.plot(q[:, 0], q[:, 1], color=RED, lw=1.5, ls=(0, (5, 4)) if c.get("dashed") else "-")
    extent = max(np.ptp(np.array(list(P.values())), axis=0).max(), 1e-9)
    extent2d = max(np.ptp(np.array(list(Q.values())), axis=0).max(), 1e-9)
    for an in spec.get("angles") or []:
        if an.get("right"):  # the square keeps its perspective: it shows the perpendicularity
            outline, label_at = angle_mark(P, an, 0.09 * extent)
            q, at = outline @ cam, label_at @ cam
        else:
            q, at = arc_on_page(Q[an["at"]], Q[an["from"]], Q[an["to"]], 0.09 * extent2d)
        ax.plot(q[:, 0], q[:, 1], color=RED, lw=1.3)
        if an.get("label"):
            requests.append(
                {
                    "text": an["label"],
                    "at": at,
                    "prefer": at - P[an["at"]] @ cam,
                    "size": 10.5,
                    "color": RED,
                    "center": True,
                    "dists": (0, 8, 14),
                    "order": 1,
                }
            )
    for p in spec["points"]:
        if not p.get("show", True):
            continue
        q = Q[p["name"]]
        away = q - centre
        away = away / np.linalg.norm(away) if np.linalg.norm(away) > 1e-9 else np.array([0.0, 1.0])
        ax.plot(q[0], q[1], "o", ms=4, color=INK)
        requests.append(
            {
                "text": p["name"],
                "at": q,
                "prefer": away,
                "size": 13,
                "weight": "bold",
                "color": INK,
                "center": True,
                "dists": (13, 18),
                "order": 0,
            }
        )
    for r in requests:
        r.setdefault("dists", (6, 11, 17))
    ax.set_aspect("equal")
    ax.margins(0.12)
    ax.axis("off")
    (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()
    if y1 - y0 < 0.25 * (x1 - x0):  # a flat figure (points on one line): room for labels and title
        mid, half = (y0 + y1) / 2, 0.125 * (x1 - x0)
        ax.set_ylim(mid - half, mid + half)
    if spec.get("title"):
        ax.set_title(spec["title"], fontsize=11, color=INK, wrap=True)
    labels.place(fig, ax, requests)
    fig.savefig(out_path, bbox_inches="tight", **labels.save_kwargs())
    plt.close(fig)
    return how


# DECISION-009 (2026-11-20): the figures of the notebook pages are drawn like by hand, in pencil, on the sepia paper
HAND_SKETCH = (1.1, 90, 3)  # matplotlib "path.sketch": amplitude, length, randomness
HAND_INK = {
    "ink": "#3b2a1a",
    "red": "#a61b1b",
    "blue": "#1f5fa8",
}  # graphite, and the colours of the marks
_SOURCE_INK = {"ink": INK, "red": RED, "blue": BLUE, "label": "#C00000"}


def hand_ink(path: Any) -> Any:
    """Recolour a figure picture from the clean palette to the pencil one, and let the paper show through where
    a label box was white. Colours that belong to no palette entry (the curves of a graph) are kept."""
    import numpy as np
    from PIL import Image

    a = np.array(Image.open(path).convert("RGBA"))
    rgb = a[..., :3].astype(float)
    src = {"ink": _SOURCE_INK["ink"], "red": _SOURCE_INK["red"], "blue": _SOURCE_INK["blue"]}
    rgbs = {k: np.array([int(v[i : i + 2], 16) for i in (1, 3, 5)], float) for k, v in src.items()}
    out = rgb.copy()
    for key, colour in rgbs.items():
        near = np.linalg.norm(rgb - colour, axis=-1) < 60
        out[near] = [int(HAND_INK[key][i : i + 2], 16) for i in (1, 3, 5)]
    a[..., :3] = out.astype(np.uint8)
    a[..., 3] = np.where(np.linalg.norm(rgb - 255.0, axis=-1) < 70, 0, a[..., 3])
    Image.fromarray(a).save(path)


def render_hand(spec: dict[str, Any], out_path: Any, image_size: Any = None) -> str:
    """The same figure as `render`, sketched in pencil on a transparent picture. A site plan stays exact:
    it is an AutoCAD-style drawing, and a wobbly road is a wrong road."""
    import matplotlib.pyplot as plt

    from tgsolver.modules.drawing.domain import handwrite

    if plan.is_plan(spec):
        return render(spec, out_path, image_size)
    handwrite._setup()  # the notebook fonts for the labels
    old = labels.PAPER
    labels.PAPER = "none"
    try:
        with plt.rc_context({"path.sketch": HAND_SKETCH}):
            how = render(spec, out_path, image_size)
    finally:
        labels.PAPER = old
    hand_ink(out_path)
    return how


def image_size(path: Any) -> Any:
    import matplotlib.image as mpimg

    h, w = mpimg.imread(path).shape[:2]
    return w, h
