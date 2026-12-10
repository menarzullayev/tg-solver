"""Pure rules of health (no database, files, network or subprocess; 0007 L3 PR H)."""

import collections
import datetime as dt
import itertools
import json
import re
from dataclasses import dataclass, field
from typing import Any

TASHKENT = dt.timezone(dt.timedelta(hours=5))  # no daylight saving in Uzbekistan
ALERT_TYPES = ("loop_silent", "infra_burst", "unplanned_restart", "daily_cost", "no_replies_24h")
REPORT_TYPE = "daily_report"
# first match wins; one log line counts once
INFRA_CLASSES = (
    ("not_readable", re.compile(r"not readable", re.I)),
    ("connection_closed", re.compile(r"server closed the connection", re.I)),
    ("timeout", re.compile(r"timed out|GEN-TIMEOUT", re.I)),
    ("rate_limit", re.compile(r"rate limit", re.I)),
    ("flood", re.compile(r"flood[_ ]?wait|floodgate", re.I)),
)
LOG_LINE = re.compile(
    r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)[,.]\d+ (DEBUG|INFO|WARNING|ERROR|CRITICAL) (.*)$", re.S
)
BAD_LEVELS = ("WARNING", "ERROR", "CRITICAL")  # an INFO line may merely mention "not readable"
RUN_LINE = re.compile(r"^--- run pid=(\d+) started (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")
STOPPED_LINE = re.compile(r"previous run pid=(\d+) was stopped by")
PLANNED_FILE = "planned-stops.jsonl"
LOG_TAIL_BYTES = 512_000


@dataclass(frozen=True)
class Thresholds:
    loop_silent_s: float = 600.0
    burst_window_s: float = 600.0
    burst_count: int = 3
    restart_window_s: float = 1800.0
    daily_cost_usd: float = 20.0
    no_replies_s: float = 86400.0
    realert_s: float = 3600.0
    report_hour: int = 9
    check_every_s: float = 60.0
    db_answer_s: float = 2.0  # readiness: the state database must answer within
    telegram_age_s: float = 300.0  # readiness: the last successful Telegram call is younger than


# ---------------------------------------------------------------- small readers (all tolerant)


def _local_ts(text: Any) -> Any:
    """'2026-11-17 12:39:04' in the machine's local time (how logging and lifecycle write it) ->
    epoch."""
    try:
        return dt.datetime.strptime(text, "%Y-%m-%d %H:%M:%S").astimezone().timestamp()
    except ValueError:
        return None


def parse_log_line(line: Any) -> Any:
    """(epoch, level, message) or None for a continuation / malformed line. service.log holds JSON
    lines; text lines are from a file written before that."""
    if line.startswith("{"):
        try:
            rec = json.loads(line)
            ts = dt.datetime.fromisoformat(rec["timestamp"]).timestamp()
            return ts, rec["level"].upper(), str(rec["event"])
        except ValueError, KeyError, TypeError, AttributeError:
            return None
    m = LOG_LINE.match(line.rstrip("\r\n"))
    if not m:
        return None
    ts = _local_ts(m.group(1))
    return None if ts is None else (ts, m.group(2), m.group(3))


def classify(message: Any) -> Any:
    for name, pat in INFRA_CLASSES:
        if pat.search(message):
            return name
    return None


def infra_errors(lines: Any, since: Any, until: Any = None) -> Any:
    """Counter of infrastructure error classes among WARNING+ log lines with since <= time <
    until."""
    out: collections.Counter[Any] = collections.Counter()
    for line in lines:
        p = parse_log_line(line)
        if (
            p is None
            or p[1] not in BAD_LEVELS
            or p[0] < since
            or (until is not None and p[0] >= until)
        ):
            continue
        name = classify(p[2])
        if name:
            out[name] += 1
    return out


@dataclass(frozen=True)
class Restart:
    pid: int
    prev_pid: int
    started: float
    planned: bool


def find_restarts(crash_lines: Any, planned: Any) -> Any:
    """Every run line after the first is a restart of the run before it; planned when that previous
    pid was stopped on purpose. Lines that are not run headers (faulthandler traces) are ignored."""
    runs = []
    for line in crash_lines:
        m = RUN_LINE.match(line)
        ts = _local_ts(m.group(2)) if m else None
        if m and ts is not None:
            runs.append((int(m.group(1)), ts))
    return [
        Restart(pid, prev, ts, prev in planned) for (prev, _), (pid, ts) in itertools.pairwise(runs)
    ]


def tashkent_day(ts: Any) -> Any:
    return dt.datetime.fromtimestamp(ts, TASHKENT).date()


def day_bounds(day: Any) -> Any:
    start = dt.datetime(day.year, day.month, day.day, tzinfo=TASHKENT)
    return start.timestamp(), (start + dt.timedelta(days=1)).timestamp()


@dataclass
class Signals:
    now: float
    loop_age: float | None = None  # seconds since the loop was last alive; None = unknown
    loop_planned: bool = False  # the run was stopped on purpose
    infra: collections.Counter[Any] = field(default_factory=collections.Counter)
    unplanned: list[Any] = field(default_factory=list)  # Restart objects inside the restart window
    cost_today: float = 0.0
    replies_24h: int | None = None  # None = not enough history to judge


# ---------------------------------------------------------------- alert engine


def _mins(seconds: Any) -> Any:
    return f"{seconds / 60:.0f} daq"


def conditions(sig: Any, th: Any = Thresholds()) -> Any:
    """{type: (active, detail)} for the five alert types."""
    out = {}
    out["loop_silent"] = (
        sig.loop_age is not None and not sig.loop_planned and sig.loop_age > th.loop_silent_s,
        f"sikl {_mins(sig.loop_age or 0)} dan beri jim (chegara {_mins(th.loop_silent_s)})",
    )
    n = sum(sig.infra.values())
    classes = ", ".join(f"{k} {v}" for k, v in sig.infra.most_common(3))
    out["infra_burst"] = (
        n >= th.burst_count,
        f"oxirgi {_mins(th.burst_window_s)} da {n} ta infratuzilma xatosi ({classes})",
    )
    last = max((r.started for r in sig.unplanned), default=None)
    when = dt.datetime.fromtimestamp(last, TASHKENT).strftime("%H:%M") if last else "?"
    out["unplanned_restart"] = (
        bool(sig.unplanned),
        f"xizmat rejasiz qayta ishga tushdi ({len(sig.unplanned)} marta, oxirgisi {when} Toshkent)",
    )
    out["daily_cost"] = (
        sig.cost_today > th.daily_cost_usd,
        f"bugungi xarajat ${sig.cost_today:.2f} (chegara ${th.daily_cost_usd:.2f})",
    )
    out["no_replies_24h"] = (
        sig.replies_24h == 0,
        f"oxirgi {th.no_replies_s / 3600:.0f} soatda guruhga bitta ham javob yuborilmadi",
    )
    return out


@dataclass
class Pending:
    type: str
    text: str
    row: tuple[Any, ...]  # (first_seen, last_sent, state) to store once it is sent


class AlertEngine:
    """Dedupe (1 alert per type per `realert_s`), recovery messages, state in health_alerts."""

    def __init__(self, conn: Any, th: Any = Thresholds()) -> None:
        self.conn, self.th = conn, th

    def row(self, typ: Any) -> Any:
        r = self.conn.alert_row(typ)
        return tuple(r) if r else (None, None, "ok")

    def _store(self, typ: Any, row: Any) -> Any:
        self.conn.alert_put(typ, row)

    def step(self, sig: Any, now: Any) -> Any:
        """Messages to send now. State changes that need no message are stored at once; the others
        only
        when `commit` is called after the message was really sent."""
        pending = []
        for typ, (active, detail) in conditions(sig, self.th).items():
            first, last, state = self.row(typ)
            due = last is None or now - last >= self.th.realert_s
            if active:
                if state == "ok" and not due:
                    self._store(typ, (now, last, "suppressed"))  # inside the hour: stay silent
                elif state == "ok" or (state == "suppressed" and due):
                    pending.append(
                        Pending(
                            typ,
                            f"ALERT [{typ}]: {detail}",
                            (first if state == "suppressed" else now, now, "alerting"),
                        )
                    )
                elif state == "alerting" and due:
                    pending.append(
                        Pending(
                            typ, f"ALERT davom etmoqda [{typ}]: {detail}", (first, now, "alerting")
                        )
                    )
            elif state == "alerting":
                pending.append(
                    Pending(
                        typ,
                        f"TIKLANDI [{typ}]: {_mins(now - (first or now))} davom etdi",
                        (first, last, "ok"),
                    )
                )
            elif state == "suppressed":
                self._store(typ, (first, last, "ok"))
        return pending

    def commit(self, p: Any) -> Any:
        self._store(p.type, p.row)


# ---------------------------------------------------------------- daily report


def _chat_label(chat: Any) -> Any:
    return "shaxsiy chat" if str(chat).lstrip("-").isdigit() else str(chat)
