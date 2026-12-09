"""`.stat [N|bugun]`: the full statistics of the service, per group and overall (owner decision of
2026-11-09). A short text summary plus two pictures: the table of groups and the daily chart."""

import collections
import datetime as dt
import re
import statistics
import time
from typing import Any, cast

from sqlalchemy import desc, distinct, func, select

from tgsolver.modules.storage.application.tables import jobs, messages, sent, usage

from . import i18n

OWNERS_KEY = "owner_ids"
THANKS = re.compile(r"ra[xh]mat|рахмат|raxmat|baraka|spasibo|спасибо", re.I)
INK, RED, GREY, GRID = "#1d3f8f", "#c62828", "#5f6b7a", "#dde6f3"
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
    start = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - dt.timedelta(
        days=days - 1
    )
    return start.timestamp()


def _num(n: Any) -> Any:
    return f"{n:,}".replace(",", " ")


def compute(store: Any, cfg: Any, live_chats: Any, days: Any = None) -> Any:
    """Everything the message shows, from state.db; read only."""
    since = _since(days)
    owners = {cfg.get("my_user_id"), *cfg.get(OWNERS_KEY, [])}
    drafts_chat = cfg.get("drafts_chat", "me")
    with store.db.transaction() as tx:
        return _compute(tx, since, owners, drafts_chat, live_chats, days)


def _compute(tx: Any, since: Any, owners: Any, drafts_chat: Any, live_chats: Any, days: Any) -> Any:
    q = tx.tuples
    chats = sorted(
        {r[0] for r in q(select(jobs.c.chat).where(jobs.c.created >= since).distinct())}
        - {drafts_chat}
    )
    msg_ts = {(r[0], r[1]): r[2] for r in q(select(messages.c.chat, messages.c.id, messages.c.ts))}
    rows, waits_all = [], []
    for c in chats:
        jobs_of = q(
            select(jobs.c.outcome, jobs.c.detail).where(jobs.c.chat == c, jobs.c.created >= since)
        )
        oc = collections.Counter(j[0] for j in jobs_of)
        drafts = sum(v for k, v in oc.items() if k.startswith("draft"))
        # one row per request: the first part's time; the parts of one batch share their request
        answers = q(
            select(
                sent.c.first_id,
                func.max(sent.c.target_id),
                func.min(sent.c.created),
                func.max(sent.c.deleted),
            )
            .where(sent.c.chat == c, sent.c.kind == "reply")
            .group_by(sent.c.first_id)
            .having(func.min(sent.c.created) >= since)
        )
        deleted = sum(a[3] for a in answers)
        waits = [a[2] - msg_ts[(c, a[1])] for a in answers if (c, a[1]) in msg_ts]
        waits = [w for w in waits if 0 < w < 6 * 3600]
        waits_all += waits
        m = q(
            select(func.count(), func.count(distinct(messages.c.sender_id))).where(
                messages.c.chat == c,
                messages.c.ts >= since,
                messages.c.sender_id.not_in(list(owners)),
            )
        )[0]
        ours = [
            r[0]
            for r in q(
                select(sent.c.msg_id).where(
                    sent.c.chat == c, sent.c.kind == "reply", sent.c.created >= since
                )
            )
        ]
        thanks = 0
        if ours:
            for (text,) in q(
                select(messages.c.text).where(
                    messages.c.chat == c,
                    messages.c.reply_to.in_(ours),
                    messages.c.sender_id.not_in(list(owners)),
                )
            ):
                thanks += bool(THANKS.search(text or ""))
        cost = q(
            select(func.coalesce(func.sum(usage.c.cost), 0)).where(
                usage.c.chat == c, usage.c.ts >= since
            )
        )[0][0]
        tasks = (
            oc["replied"]
            + oc["replied_assumed"]
            + oc["confirmed"]
            + oc["checked_ok"]
            + oc["asked"]
            + drafts
        )
        rows.append(
            {
                "chat": c,
                "live": c in live_chats,
                "msgs": m[0],
                "people": m[1],
                "tasks": tasks,
                "answers": len(answers),
                "alive": len(answers) - deleted,
                "deleted": deleted,
                "drafts": drafts,
                "checked": oc["checked_ok"],
                "wait": statistics.median(waits) / 60 if waits else None,
                "thanks": thanks,
                "cost": cost,
            }
        )
    rows.sort(key=lambda r: (-r["answers"], -r["tasks"]))
    total = {
        k: sum(r[k] for r in rows)
        for k in (
            "msgs",
            "tasks",
            "answers",
            "alive",
            "deleted",
            "drafts",
            "checked",
            "thanks",
            "cost",
        )
    }
    total["wait"] = statistics.median(waits_all) / 60 if waits_all else None
    reasons: collections.Counter[Any] = collections.Counter()
    for o, d in q(
        select(jobs.c.outcome, jobs.c.detail).where(
            jobs.c.outcome.like("draft%"), jobs.c.created >= since, jobs.c.chat != drafts_chat
        )
    ):
        key = o if o != "draft" else (d or "").split(":")[0].split("(")[0].strip()
        if key.startswith(("qoralama rejimi", "replay rejimi")):
            continue
        label = (
            i18n.text(REASONS[key])
            if key in REASONS
            else key[:24] or i18n.text("stats-reason-other")
        )
        reasons[label] += 1
    stages = q(
        select(
            usage.c.stage,
            usage.c.model,
            func.count(),
            func.sum(usage.c.cost),
        )
        .where(usage.c.ts >= since)
        .group_by(usage.c.stage, usage.c.model)
        .order_by(desc(func.sum(usage.c.cost)))
    )
    usage_from = q(select(func.min(usage.c.ts)))[0][0]
    daily: collections.OrderedDict[Any, Any] = collections.OrderedDict()
    start = max(since, time.time() - 30 * 86400)
    for (ts,) in q(
        select(func.min(sent.c.created))
        .where(sent.c.kind == "reply", sent.c.created >= start, sent.c.chat != drafts_chat)
        .group_by(sent.c.chat, sent.c.first_id)
    ):
        daily.setdefault(dt.date.fromtimestamp(ts), collections.Counter())["answers"] += 1
    for ts, cost in q(select(usage.c.ts, usage.c.cost).where(usage.c.ts >= start)):
        daily.setdefault(dt.date.fromtimestamp(ts), collections.Counter())["cost"] += cost
    first = q(select(func.min(jobs.c.created)).where(jobs.c.created >= since))[0][0]
    # cost per answer only over the time usage is recorded: all-time answers made it look cheaper
    priced = q(
        select(func.count()).select_from(
            select(sent.c.chat)
            .where(sent.c.kind == "reply", sent.c.chat != drafts_chat)
            .group_by(sent.c.chat, sent.c.first_id)
            .having(func.min(sent.c.created) >= max(since, usage_from or 0))
            .subquery()
        )
    )[0][0]
    return {
        "days": days,
        "rows": rows,
        "total": total,
        "reasons": reasons.most_common(6),
        "stages": stages,
        "usage_from": usage_from,
        "daily": dict(sorted(daily.items())),
        "first": first,
        "priced": priced,
        "live": len(live_chats),
        "figures": q(
            select(func.count()).where(
                sent.c.kind == "reply",
                sent.c.figure.is_not(None),
                sent.c.msg_id == sent.c.first_id,
                sent.c.created >= since,
            )
        )[0][0],
    }


def period_text(data: Any) -> Any:
    first = dt.datetime.fromtimestamp(data["first"]).strftime("%Y-%m-%d") if data["first"] else "—"
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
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
                date=dt.datetime.fromtimestamp(data["usage_from"]).strftime("%m-%d"),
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


def render(data: Any, out_dir: Any) -> Any:
    """Two PNGs: the table of groups and the daily chart. Returns their paths (the chart only when there
    is more than one day to show)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    paths = []
    head = [
        i18n.text("stats-h-group"),
        i18n.text("stats-h-live"),
        i18n.text("stats-h-msgs"),
        i18n.text("stats-h-people"),
        i18n.text("stats-h-tasks"),
        i18n.text("stats-h-answers"),
        i18n.text("stats-h-alive"),
        i18n.text("stats-h-deleted"),
        i18n.text("stats-h-drafts"),
        i18n.text("stats-h-checked"),
        i18n.text("stats-h-wait"),
        i18n.text("stats-h-thanks"),
        i18n.text("stats-h-cost"),
    ]
    body = []
    for r in data["rows"]:
        body.append(
            [
                r["chat"][:26],
                i18n.text("stats-yes") if r["live"] else "—",
                _num(r["msgs"]),
                r["people"],
                r["tasks"],
                r["answers"],
                r["alive"],
                r["deleted"],
                r["drafts"],
                r["checked"],
                f"{r['wait']:.1f}m".replace(".", ",") if r["wait"] is not None else "—",
                r["thanks"],
                f"${r['cost']:.2f}".replace(".", ","),
            ]
        )
    t = data["total"]
    body.append(
        [
            i18n.text("stats-total"),
            data["live"],
            _num(t["msgs"]),
            "",
            t["tasks"],
            t["answers"],
            t["alive"],
            t["deleted"],
            t["drafts"],
            t["checked"],
            f"{t['wait']:.1f}m".replace(".", ",") if t["wait"] is not None else "—",
            t["thanks"],
            f"${t['cost']:.2f}".replace(".", ","),
        ]
    )
    h = 0.9 + 0.32 * (len(body) + 1)
    fig, ax = plt.subplots(figsize=(14, h), dpi=150)
    ax.axis("off")
    tab = ax.table(
        cellText=[[str(c) for c in row] for row in body],
        colLabels=head,
        loc="upper center",
        cellLoc="center",
        colLoc="center",
        colWidths=[0.2] + [0.07] * (len(head) - 1),
    )
    tab.auto_set_font_size(False)
    tab.set_fontsize(10)
    for j in range(len(head)):
        tab[0, j].get_text().set_fontsize(9)
    tab.scale(1, 1.45)
    for (i, j), cell in tab.get_celld().items():
        cell.set_edgecolor(GRID)
        if i == 0:
            cell.set_facecolor(INK)
            cell.get_text().set_color("white")
            cell.get_text().set_fontweight("bold")
        elif i == len(body):
            cell.set_facecolor("#eef2fa")
            cell.get_text().set_fontweight("bold")
        elif i % 2 == 0:
            cell.set_facecolor("#f7f9fd")
        if j == 0 and i > 0:
            cast(Any, cell.get_text()).set_ha("left")
            cast(Any, cell)._loc = "left"
    ax.set_title(
        i18n.text("stats-chart-groups", period=period_text(data)),
        color=INK,
        fontsize=14,
        loc="left",
        pad=8,
    )
    p = out_dir / "stat_groups.png"
    fig.savefig(p, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    paths.append(p)

    daily = data["daily"]
    if len(daily) > 1:
        first, last = min(daily), max(daily)
        days = [
            first + dt.timedelta(days=k) for k in range((last - first).days + 1)
        ]  # no gaps on the axis
        answers = [daily.get(d, {}).get("answers", 0) for d in days]
        recorded = dt.date.fromtimestamp(data["usage_from"]) if data["usage_from"] else None
        # cost exists only since usage was recorded: before that it is unknown, not zero
        costs = [
            daily.get(d, {}).get("cost", 0) if recorded and d >= recorded else None for d in days
        ]
        fig, ax = plt.subplots(figsize=(12, 4.6), dpi=150)
        x = range(len(days))
        bars = ax.bar(x, answers, color=INK, alpha=0.85, label=i18n.text("stats-chart-answers"))
        for b, v in zip(bars, answers):
            if v:
                ax.text(
                    b.get_x() + b.get_width() / 2,
                    v,
                    str(v),
                    ha="center",
                    va="bottom",
                    fontsize=9,
                    color=INK,
                )
        ax.set_ylabel(i18n.text("stats-chart-answers"), color=INK)
        ax.set_xticks(list(x))
        ax.set_xticklabels([d.strftime("%m-%d") for d in days], rotation=45, ha="right", fontsize=9)
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color=GRID)
        ax.set_axisbelow(True)
        if any(costs):
            ax2 = ax.twinx()
            known = [(k, c) for k, c in zip(x, costs) if c is not None]
            ax2.plot(
                [k for k, _ in known],
                [c for _, c in known],
                color=RED,
                marker="o",
                lw=2,
                label=i18n.text("stats-chart-cost"),
            )
            ax2.set_ylabel(i18n.text("stats-chart-cost"), color=RED)
            ax2.spines[["top"]].set_visible(False)
            ax2.set_ylim(bottom=0)
        ax.set_title(i18n.text("stats-chart-daily"), color=INK, fontsize=13, loc="left")
        fig.tight_layout()
        p = out_dir / "stat_daily.png"
        fig.savefig(p, facecolor="white")
        plt.close(fig)
        paths.append(p)
    return paths
