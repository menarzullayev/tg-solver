"""Period parsing and report wording for the owner statistics: pure, no database (0007 L3 PR E)."""

import datetime as dt
import re
from typing import Any

from tgsolver.shared import i18n

THANKS = re.compile(r"ra[xh]mat|рахмат|raxmat|baraka|spasibo|спасибо", re.I)
REASONS = {
    "draft_need_clarification": "stats-reason-clarify",
    "draft_cannot_solve": "stats-reason-cannot-solve",
    "tekshiruv": "stats-reason-check",
    "shart o'zgartirildi": "stats-reason-condition",
    "kimyo tekshiruvi": "stats-reason-chem",
    "varaqda formula chizilmadi": "stats-reason-formula",
    "ishonch past": "stats-reason-low-confidence",
    "chizma so'ralgan, lekin chizma tekshiruvdan o'tmadi": "stats-reason-figure",
    "takroriy e'tiroz": "stats-reason-objection",
}


def parse_period(arg: Any) -> Any:
    """None for all time, else the number of days; raises ValueError on anything else."""
    arg = (arg or "").strip().lower()
    if not arg:
        return None
    if arg in ("bugun", "today"):
        return 1
    days = int(arg)
    if not 1 <= days <= 3650:
        raise ValueError(arg)
    return days


def _since(days: Any) -> Any:
    if days is None:
        return 0.0
    start = dt.datetime.now(dt.datetime.now().astimezone().tzinfo).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - dt.timedelta(days=days - 1)
    return start.timestamp()


def _num(n: Any) -> Any:
    return f"{n:,}".replace(",", " ")


def period_text(data: Any) -> Any:
    first = (
        dt.datetime.fromtimestamp(data["first"], dt.datetime.now().astimezone().tzinfo).strftime(
            "%Y-%m-%d"
        )
        if data["first"]
        else "—"
    )
    now = dt.datetime.now(dt.datetime.now().astimezone().tzinfo).strftime("%Y-%m-%d %H:%M")
    if data["days"] is None:
        return i18n.text("stats-period-since", first=first, now=now)
    if data["days"] == 1:
        return i18n.text("stats-period-today")
    return i18n.text("stats-period-days", days=data["days"])


def text(data: Any) -> Any:
    """The summary under the pictures; short enough for an album caption (1024 characters)."""
    t, rows = data["total"], data["rows"]
    lines = [i18n.text("stats-header", period=period_text(data)), ""]
    lines.append(i18n.text("stats-groups", live=data["live"], active=len(rows)))
    lines.append(i18n.text("stats-messages", msgs=_num(t["msgs"]), tasks=_num(t["tasks"])))
    lines.append(
        i18n.text(
            "stats-answers", answers=_num(t["answers"]), alive=t["alive"], deleted=t["deleted"]
        )
    )
    lines.append(
        i18n.text("stats-drafts", drafts=t["drafts"], checked=t["checked"], figures=data["figures"])
    )
    if t["wait"] is not None:
        lines.append(i18n.text("stats-wait", wait=f"{t['wait']:.1f}".replace(".", ",")))
    lines.append(i18n.text("stats-thanks", thanks=t["thanks"]))
    if data["priced"] and t["cost"]:
        lines.append(
            i18n.text(
                "stats-cost",
                cost=f"{t['cost']:.2f}".replace(".", ","),
                per=f"{t['cost'] / data['priced']:.2f}".replace(".", ","),
            )
        )
    if data["usage_from"] and (data["days"] is None or _since(data["days"]) < data["usage_from"]):
        lines.append(
            i18n.text(
                "stats-usage-from",
                date=dt.datetime.fromtimestamp(
                    data["usage_from"], dt.datetime.now().astimezone().tzinfo
                ).strftime("%m-%d"),
            )
        )
    if rows:
        top = rows[0]
        lines.append(i18n.text("stats-top", chat=top["chat"], answers=top["answers"]))
    if data["reasons"]:
        lines.append(
            i18n.text(
                "stats-reasons",
                list=", ".join(f"{k} {v}" for k, v in data["reasons"][:4]),
            )
        )
    out = "\n".join(lines)
    return out[:1000]
