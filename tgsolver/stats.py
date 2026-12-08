"""`.stat [N|bugun]`: the full statistics of the service, per group and overall (owner decision of
2026-11-09). A short text summary plus two pictures: the table of groups and the daily chart."""

import collections
import datetime as dt
import re
import statistics
import time
from collections.abc import Callable
from typing import Any, cast

OWNERS_KEY = "owner_ids"
THANKS = re.compile(r"ra[xh]mat|рахмат|raxmat|baraka|spasibo|спасибо", re.I)
INK, RED, GREY, GRID = "#1d3f8f", "#c62828", "#5f6b7a", "#dde6f3"
REASONS = {
    "draft_need_clarification": "aniqlashtirish kerak",
    "draft_cannot_solve": "yechib bo'lmaydi",
    "tekshiruv": "tekshiruv o'tmadi",
    "shart o'zgartirildi": "shart o'zgargan",
    "kimyo tekshiruvi": "kimyo tekshiruvi",
    "varaqda formula chizilmadi": "formula chizilmadi",
    "ishonch past": "ishonch past",
    "chizma so'ralgan, lekin chizma tekshiruvdan o'tmadi": "chizma o'tmadi",
    "takroriy e'tiroz": "takroriy e'tiroz",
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


def compute(db: Any, cfg: Any, live_chats: Any, days: Any = None) -> Any:
    """Everything the message shows, from state.db; read only."""
    since = _since(days)
    owners = {cfg.get("my_user_id"), *cfg.get(OWNERS_KEY, [])}
    drafts_chat = cfg.get("drafts_chat", "me")
    q: Callable[..., list[Any]] = lambda sql, *a: db.execute(sql, a).fetchall()
    chats = sorted(
        {r[0] for r in q("SELECT DISTINCT chat FROM jobs WHERE created>=?", since)} - {drafts_chat}
    )
    msg_ts = {(r[0], r[1]): r[2] for r in q("SELECT chat, id, ts FROM messages")}
    rows, waits_all = [], []
    for c in chats:
        jobs = q("SELECT outcome, detail FROM jobs WHERE chat=? AND created>=?", c, since)
        oc = collections.Counter(j[0] for j in jobs)
        drafts = sum(v for k, v in oc.items() if k.startswith("draft"))
        answers = q(
            "SELECT first_id, target_id, min(created), max(deleted) FROM sent WHERE chat=? AND kind='reply' "
            "GROUP BY first_id HAVING min(created)>=?",
            c,
            since,
        )
        deleted = sum(a[3] for a in answers)
        waits = [a[2] - msg_ts[(c, a[1])] for a in answers if (c, a[1]) in msg_ts]
        waits = [w for w in waits if 0 < w < 6 * 3600]
        waits_all += waits
        ph = ",".join("?" * len(owners))
        m = q(
            f"SELECT count(*), count(DISTINCT sender_id) FROM messages WHERE chat=? AND ts>=? AND sender_id NOT IN ({ph})",
            c,
            since,
            *owners,
        )[0]
        ours = [
            r[0]
            for r in q(
                "SELECT msg_id FROM sent WHERE chat=? AND kind='reply' AND created>=?", c, since
            )
        ]
        thanks = 0
        if ours:
            for (text,) in q(
                f"SELECT text FROM messages WHERE chat=? AND reply_to IN ({','.join('?' * len(ours))}) "
                f"AND sender_id NOT IN ({ph})",
                c,
                *ours,
                *owners,
            ):
                thanks += bool(THANKS.search(text or ""))
        cost = q("SELECT coalesce(sum(cost), 0) FROM usage WHERE chat=? AND ts>=?", c, since)[0][0]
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
        "SELECT outcome, detail FROM jobs WHERE outcome LIKE 'draft%' AND created>=? AND chat!=?",
        since,
        drafts_chat,
    ):
        key = o if o != "draft" else (d or "").split(":")[0].split("(")[0].strip()
        if key.startswith(("qoralama rejimi", "replay rejimi")):
            continue
        reasons[REASONS.get(key, key[:24] or "boshqa")] += 1
    stages = q(
        "SELECT stage, model, count(*), sum(cost) FROM usage WHERE ts>=? GROUP BY stage, model "
        "ORDER BY sum(cost) DESC",
        since,
    )
    usage_from = q("SELECT min(ts) FROM usage")[0][0]
    daily: collections.OrderedDict[Any, Any] = collections.OrderedDict()
    start = max(since, time.time() - 30 * 86400)
    for (ts,) in q(
        "SELECT min(created) FROM sent WHERE kind='reply' AND created>=? AND chat!=? GROUP BY chat, first_id",
        start,
        drafts_chat,
    ):
        daily.setdefault(dt.date.fromtimestamp(ts), collections.Counter())["answers"] += 1
    for ts, cost in q("SELECT ts, cost FROM usage WHERE ts>=?", start):
        daily.setdefault(dt.date.fromtimestamp(ts), collections.Counter())["cost"] += cost
    first = q("SELECT min(created) FROM jobs WHERE created>=?", since)[0][0]
    # cost per answer only over the time usage is recorded: all-time answers made it look cheaper
    priced = q(
        "SELECT count(*) FROM (SELECT 1 FROM sent WHERE kind='reply' AND chat!=? GROUP BY chat, first_id "
        "HAVING min(created)>=?)",
        drafts_chat,
        max(since, usage_from or 0),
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
            "SELECT count(*) FROM sent WHERE kind='reply' AND figure IS NOT NULL "
            "AND msg_id=first_id AND created>=?",
            since,
        )[0][0],
    }


def period_text(data: Any) -> Any:
    first = dt.datetime.fromtimestamp(data["first"]).strftime("%Y-%m-%d") if data["first"] else "—"
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    if data["days"] is None:
        return f"boshidan ({first}) {now} gacha"
    return "bugun" if data["days"] == 1 else f"oxirgi {data['days']} kun"


def text(data: Any) -> Any:
    """The summary under the pictures; short enough for an album caption (1024 characters)."""
    t, rows = data["total"], data["rows"]
    lines = [f"📊 tg-solver statistikasi — {period_text(data)}", ""]
    lines.append(f"Guruhlar: {data['live']} jonli, {len(rows)} faol")
    lines.append(f"Xabarlar: {_num(t['msgs'])} · masalalar: {_num(t['tasks'])}")
    lines.append(f"Javoblar: {_num(t['answers'])} (turibdi {t['alive']}, o'chgan {t['deleted']})")
    lines.append(
        f"Qoralama: {t['drafts']} · \"to'g'ri\" tekshiruv: {t['checked']} · chizmali: {data['figures']}"
    )
    if t["wait"] is not None:
        lines.append(f"Javob vaqti (mediana): {t['wait']:.1f} daq".replace(".", ","))
    lines.append(f'"Rahmat" reply\'lari: {t["thanks"]}')
    if data["priced"] and t["cost"]:
        lines.append(
            f"Xarajat: ${t['cost']:.2f} · 1 javob ≈ ${t['cost'] / data['priced']:.2f}".replace(
                ".", ","
            )
        )
    if data["usage_from"] and (data["days"] is None or _since(data["days"]) < data["usage_from"]):
        lines.append(
            f"(xarajat {dt.datetime.fromtimestamp(data['usage_from']).strftime('%m-%d')} dan yozilgan)"
        )
    if rows:
        top = rows[0]
        lines.append(f"Eng faol: {top['chat']} ({top['answers']} javob)")
    if data["reasons"]:
        lines.append("Qoralama sabablari: " + ", ".join(f"{k} {v}" for k, v in data["reasons"][:4]))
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
        "Guruh",
        "Jonli",
        "Xabar",
        "Odam",
        "Masala",
        "Javob",
        "Turibdi",
        "O'chgan",
        "Qoralama",
        "To'g'ri",
        "Kutish",
        "Rahmat",
        "Xarajat",
    ]
    body = []
    for r in data["rows"]:
        body.append(
            [
                r["chat"][:26],
                "ha" if r["live"] else "—",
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
            "JAMI",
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
    ax.set_title(f"Guruhlar — {period_text(data)}", color=INK, fontsize=14, loc="left", pad=8)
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
        bars = ax.bar(x, answers, color=INK, alpha=0.85, label="Javoblar")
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
        ax.set_ylabel("Javoblar", color=INK)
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
                label="Xarajat, $",
            )
            ax2.set_ylabel("Xarajat, $", color=RED)
            ax2.spines[["top"]].set_visible(False)
            ax2.set_ylim(bottom=0)
        ax.set_title("Kunlar bo'yicha (oxirgi 30 kun gacha)", color=INK, fontsize=13, loc="left")
        fig.tight_layout()
        p = out_dir / "stat_daily.png"
        fig.savefig(p, facecolor="white")
        plt.close(fig)
        paths.append(p)
    return paths
