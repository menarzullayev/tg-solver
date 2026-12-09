"""Collision-free placement of the labels of a geometry figure.

Labels used to be put at a fixed offset beside their segment, point or angle, so they sat on
each other, on points and on lines ("12" on a right-angle mark and "60°" against "10" in
Milliy_Sertifikat_BMBA 1014645; in 45 past figures: 10 label-label, 2 label-point and 100
label-line collisions). Here every label tries a ring of positions around its anchor and takes
the cheapest: overlapping another label costs most, then covering a point, then crossing a line,
then the distance from where it belongs.
"""

import math
from typing import Any

import numpy as np

from tgsolver.modules.drawing.infrastructure.graph import label_anchor

PAPER = "white"  # "none": a transparent picture, for the hand-drawn figures of the notebook pages


def save_kwargs() -> dict[str, Any]:
    """savefig arguments of every renderer: a white picture, or a transparent one for the notebook
    paper."""
    return {"facecolor": PAPER, "transparent": PAPER == "none"}


DIRECTIONS = 16
SAMPLES = 40  # points per drawn segment used to test crossings
GAP = 2.0  # points of free space kept between two labels


def _obstacles(ax: Any) -> tuple[Any, Any, Any]:
    """Drawn points and samples along drawn lines, in display pixels."""
    to_px = ax.transData.transform
    points: list[Any] = []
    samples: Any = []
    owner: list[tuple[int, int]] = []
    for k, ln in enumerate(ax.lines):
        xy = np.c_[ln.get_xdata(), ln.get_ydata()].astype(float)
        if len(xy) == 1 and ln.get_marker() not in (None, "None", ""):
            points.append(to_px(xy)[0])
        elif len(xy) >= 2:
            px = to_px(xy)
            for i in range(len(px) - 1):
                t = np.linspace(0, 1, SAMPLES)[:, None]
                samples.append(px[i] + t * (px[i + 1] - px[i]))
                owner += [(k, i)] * SAMPLES
    samples = np.vstack(samples) if samples else np.zeros((0, 2))
    return np.array(points).reshape(-1, 2), samples, np.array(owner).reshape(-1, 2)


def _overlap(a: Any, b: Any) -> float:
    w = min(a.x1, b.x1) - max(a.x0, b.x0)
    h = min(a.y1, b.y1) - max(a.y0, b.y0)
    return w * h if w > 0 and h > 0 else 0.0


def _candidates(req: dict[str, Any]) -> list[tuple[float, Any, int]]:
    """(offset in points, direction) pairs, the preferred one first."""
    prefer = np.asarray(req.get("prefer", (0.0, 1.0)), float)
    n = np.linalg.norm(prefer)
    prefer = prefer / n if n > 1e-9 else np.array([0.0, 1.0])
    base = math.atan2(prefer[1], prefer[0])
    out: list[tuple[float, Any, int]] = []
    for dist in req["dists"]:
        for k in range(DIRECTIONS):
            # 0, +1, -1, +2, -2 ... steps away from the preferred direction
            step = (k + 1) // 2 * (1 if k % 2 else -1)
            a = base + step * 2 * math.pi / DIRECTIONS
            out.append((dist, np.array([math.cos(a), math.sin(a)]), abs(step)))
            if dist == 0:
                break
    return out


def place(fig: Any, ax: Any, requests: list[dict[str, Any]]) -> None:
    """Draw the labels where they collide least. Points' names first, then angles, then segments."""
    if not requests:
        return
    fig.canvas.draw()  # the final limits and aspect
    renderer = fig.canvas.get_renderer()
    gap = renderer.points_to_pixels(GAP)
    points, samples, owner = _obstacles(ax)
    to_px = ax.transData.transform
    # the title is an obstacle too: in a flat figure labels above the line ran into it
    # (Math_02010 1788053)
    placed = [ax.title.get_window_extent(renderer)] if ax.title.get_text() else []
    for req in sorted(requests, key=lambda r: r.get("order", 2)):
        anchor = to_px(np.asarray(req["at"], float)[:2])
        best: tuple[float, float, Any, str, str] | None = None
        for dist, direction, step in _candidates(req):
            if req.get("center"):
                ha, va = "center", "center"
            else:
                ha, va = label_anchor(direction)
            t = ax.annotate(
                req["text"],
                req["at"],
                textcoords="offset points",
                xytext=direction * dist,
                fontsize=req["size"],
                fontweight=req.get("weight", "normal"),
                ha=ha,
                va=va,
                color=req["color"],
                zorder=6,
                bbox={"boxstyle": "round,pad=0.12", "fc": "white", "ec": "none", "alpha": 0.75}
                if req.get("box")
                else None,
            )
            box = t.get_window_extent(renderer)
            t.remove()
            area = max(box.width * box.height, 1.0)
            # labels that only touched cost nothing and read as one ("60°150°", IDC_chat 166500)
            near = box.padded(gap)
            cost = sum(_overlap(near, p) for p in placed) / area * 1000
            inner = box.shrunk(0.85, 0.75)
            for p in points:
                if (
                    np.linalg.norm(p - anchor) > 1.5
                    and inner.x0 <= p[0] <= inner.x1
                    and inner.y0 <= p[1] <= inner.y1
                ):
                    cost += 400
            if len(samples):
                inside = (
                    (samples[:, 0] >= inner.x0)
                    & (samples[:, 0] <= inner.x1)
                    & (samples[:, 1] >= inner.y0)
                    & (samples[:, 1] <= inner.y1)
                )
                cost += 60 * len({tuple(o) for o in owner[inside]})
            cost += 0.8 * dist + 4 * step
            if best is None or cost < best[0]:
                best = (cost, dist, direction, ha, va)
            if cost < 1e-9:
                break
        if best is None:
            raise RuntimeError("no candidate position for a label")
        _, dist, direction, ha, va = best
        t = ax.annotate(
            req["text"],
            req["at"],
            textcoords="offset points",
            xytext=direction * dist,
            fontsize=req["size"],
            fontweight=req.get("weight", "normal"),
            ha=ha,
            va=va,
            color=req["color"],
            zorder=6,
            bbox={"boxstyle": "round,pad=0.12", "fc": "white", "ec": "none", "alpha": 0.75}
            if req.get("box")
            else None,
        )
        placed.append(t.get_window_extent(renderer))
