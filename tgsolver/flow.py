"""Calendar chart of a non-rhythmic construction flow, with the workers-per-day chart under it.

The model gives only data: the sections in the chosen order, the rhythm of every process on
every section, and the crew size of every process. The schedule itself (continuous crews:
each process works its sections back to back, shifted as little as possible so that no
section is started before the previous process has finished it) is computed here, so the
drawing always agrees with the arithmetic of the method, whatever the reply says.
"""

import itertools
import math
from typing import Any

from . import labels as paper

MAX_SECTIONS, MAX_PROCESSES = 12, 12
COLOURS = [
    "#4e79a7",
    "#f28e2b",
    "#59a14f",
    "#e15759",
    "#76b7b2",
    "#edc948",
    "#b07aa1",
    "#ff9da7",
    "#9c755f",
    "#bab0ac",
    "#86bcb6",
    "#d37295",
]

FLOW_SCHEMA = {
    "type": "object",
    "required": ["sections", "durations", "workers"],
    "properties": {
        "sections": {"type": "array", "items": {"type": "string"}},
        "durations": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
        "workers": {"type": "array", "items": {"type": "number"}},
    },
}


class FlowError(ValueError):
    pass


def is_flow(spec: Any) -> bool:
    return bool((spec.get("flow") or {}).get("sections"))


def validate(flow: dict[str, Any]) -> Any:
    """Return (sections, durations, workers); raise FlowError when it cannot be drawn safely."""
    sections = [str(s) for s in flow.get("sections") or []]
    rows = flow.get("durations") or []
    workers = flow.get("workers") or []
    if not 2 <= len(sections) <= MAX_SECTIONS or len(set(sections)) != len(sections):
        raise FlowError(f"need 2..{MAX_SECTIONS} different sections, got {sections}")
    if any(not s or len(s) > 6 for s in sections):
        raise FlowError("section name must be 1..6 characters")
    if len(rows) != len(sections):
        raise FlowError("one row of durations per section is needed")
    n = len(rows[0]) if rows else 0
    if not 2 <= n <= MAX_PROCESSES or any(len(r) != n for r in rows):
        raise FlowError(f"every section needs the same 2..{MAX_PROCESSES} process durations")
    for v in [v for r in rows for v in r] + list(workers):
        if (
            isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not math.isfinite(v)
            or not 0 <= v <= 1000
        ):
            raise FlowError(f"bad number: {v!r}")
    if workers and len(workers) != n:
        raise FlowError("workers: one number per process, or none")
    return sections, [[float(v) for v in r] for r in rows], [float(w) for w in workers]


def schedule(durations: Any) -> Any:
    """Start day of every process with continuous crews, the shifts K, and the total T."""
    m, n = len(durations), len(durations[0])
    starts, shifts = [0.0], []
    for j in range(n - 1):
        done = before = 0.0
        k = -math.inf
        for i in range(m):
            done += durations[i][j]
            k = max(k, done - before)
            before += durations[i][j + 1]
        shifts.append(k)
        starts.append(starts[-1] + k)
    total = starts[-1] + sum(r[n - 1] for r in durations)
    return starts, shifts, total


def crew_days(durations: Any, workers: Any) -> Any:
    """[(from_day, to_day, workers)] steps: a crew is on site from its first start to its last finish."""
    starts, _, total = schedule(durations)
    ends = [s + sum(r[j] for r in durations) for j, s in enumerate(starts)]
    cuts = sorted(set(starts + ends + [0.0, total]))
    steps: list[Any] = []
    for a, b in itertools.pairwise(cuts):
        w = sum(workers[j] for j in range(len(starts)) if starts[j] <= a < ends[j])
        if steps and steps[-1][2] == w:
            steps[-1] = (steps[-1][0], b, w)
        else:
            steps.append((a, b, w))
    return steps


def _fmt(v: Any) -> Any:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def render(spec: Any, out_path: Any) -> str:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch, Rectangle

    sections, rows, workers = validate(spec["flow"])
    starts, _, total = schedule(rows)
    n = len(starts)
    panels = 2 if workers else 1
    fig, axes = plt.subplots(
        panels,
        1,
        figsize=(9, 4.2 + 0.32 * n + (3.6 if workers else 0)),
        dpi=170,
        sharex=True,
        squeeze=False,
        gridspec_kw={"height_ratios": [1.25, 1][:panels], "hspace": 0.08},
    )
    top = axes[0][0]
    span = max(total, 1.0)
    for j in range(n):
        y, t = n - j, starts[j]
        for i, name in enumerate(sections):
            d = rows[i][j]
            top.add_patch(
                Rectangle((t, y - 0.32), d, 0.64, facecolor=COLOURS[i], edgecolor="white", lw=1)
            )
            if d >= span / 28:
                top.text(
                    t + d / 2,
                    y,
                    name,
                    ha="center",
                    va="center",
                    fontsize=7.5,
                    color="white",
                    fontweight="bold",
                )
            t += d
        top.text(
            starts[j] - span / 80,
            y,
            _fmt(starts[j]),
            ha="right",
            va="center",
            fontsize=8,
            color="#555",
        )
        crew = f"  ({_fmt(workers[j])} ishchi)" if workers else ""
        top.text(t + span / 80, y, _fmt(t) + crew, ha="left", va="center", fontsize=8, color="#333")
    top.set_yticks(range(1, n + 1))
    top.set_yticklabels([f"{j}-jarayon" for j in range(n, 0, -1)])
    top.set_ylim(0.4, n + 1.2)
    top.legend(
        handles=[Patch(color=COLOURS[i], label=f"{s}") for i, s in enumerate(sections)],
        ncol=min(len(sections), 8),
        loc="upper center",
        bbox_to_anchor=(0.5, 1.0),
        fontsize=8.5,
        frameon=False,
        handlelength=1.2,
        columnspacing=1.2,
        title="qamrovlar",
        title_fontsize=8,
    )
    title = str(spec.get("title") or "")
    head = f"qamrovlar tartibi: {', '.join(sections)};  T = {_fmt(total)} kun"
    top.set_title(f"{title}\n{head}" if title else head, fontsize=11.5, fontweight="bold")
    for ax in [a[0] for a in axes]:
        ax.grid(axis="x", alpha=0.25)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    if workers:
        low = axes[1][0]
        steps = crew_days(rows, workers)
        peak = max(w for _, _, w in steps)
        low.stairs(
            [w for _, _, w in steps],
            [a for a, _, _ in steps] + [steps[-1][1]],
            fill=True,
            color="#dbe8f5",
            edgecolor="#1f4e79",
            lw=2,
        )
        for k, (a, b, w) in enumerate(steps):
            wide = b - a >= span / 25
            rising = k + 1 < len(steps) and steps[k + 1][2] > w
            x = (a + b) / 2 if wide else (a - span / 120 if rising else b + span / 120)
            low.text(
                x,
                w + peak * 0.03,
                _fmt(w),
                ha="center" if wide else ("right" if rising else "left"),
                fontsize=8.5,
                color="#1f4e79",
                bbox={"fc": "white", "ec": "none", "pad": 0.5, "alpha": 0.85},
            )
        low.axhline(peak, color="#c0392b", ls="--", lw=1)
        low.text(
            total, peak * 1.05, f"N max = {_fmt(peak)}", ha="right", color="#c0392b", fontsize=9
        )
        man_days = sum((b - a) * w for a, b, w in steps)
        low.text(
            0.01,
            0.97,
            f"Jami: {_fmt(man_days)} kishi-kun",
            transform=low.transAxes,
            va="top",
            fontsize=8.5,
            color="#555",
        )
        low.set_ylim(0, peak * 1.15)
        low.set_ylabel("ishchilar soni, kishi")
        low.grid(alpha=0.25)
    bottom = axes[-1][0]
    bottom.set_xlim(-span * 0.06, span * 1.18)
    bottom.set_xlabel("vaqt, kun")
    fig.savefig(out_path, bbox_inches="tight", **paper.save_kwargs())
    plt.close(fig)
    return "flow"
