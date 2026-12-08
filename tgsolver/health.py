"""Health alerts and the daily report (DECISION-006 R2, owner-approved 2026-11-17).

Pure logic: the clock, the sender and the paths are injected; nothing here talks to Telegram or the
network. The service calls `Monitor.tick(now, send)` once per poll; it returns the messages to post
(to `drafts_chat`) and, when `send` is given, posts them itself.

Five alert types, each at most once per hour, each followed by one "recovered" message:
  loop_silent       the service loop did not run for > 10 min (run.json heartbeat)
  infra_burst       >= 3 infrastructure errors in the last 10 min (service.log)
  unplanned_restart a new run in crash.log whose predecessor was not stopped on purpose
  daily_cost        usage.cost of the current Tashkent day > $20
  no_replies_24h    no answer posted in a group for 24 h (only once the db is older than 24 h)

Only aggregates are read or written: counts, ages, costs. No message text, no names.
"""

import collections
import datetime as dt
import itertools
import json
import re
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

TASHKENT = dt.timezone(dt.timedelta(hours=5))  # no daylight saving in Uzbekistan
ALERT_TYPES = ("loop_silent", "infra_burst", "unplanned_restart", "daily_cost", "no_replies_24h")
REPORT_TYPE = "daily_report"

SCHEMA = """
CREATE TABLE IF NOT EXISTS health_alerts (
  type TEXT PRIMARY KEY, first_seen REAL, last_sent REAL, state TEXT);
"""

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


# ---------------------------------------------------------------- small readers (all tolerant)


def _local_ts(text: Any) -> Any:
    """'2026-11-17 12:39:04' in the machine's local time (how logging and lifecycle write it) -> epoch."""
    try:
        return dt.datetime.strptime(text, "%Y-%m-%d %H:%M:%S").timestamp()
    except ValueError:
        return None


def parse_log_line(line: Any) -> Any:
    """(epoch, level, message) or None for a continuation / malformed line."""
    m = LOG_LINE.match(line.rstrip("\r\n"))
    if not m:
        return None
    ts = _local_ts(m.group(1))
    return None if ts is None else (ts, m.group(2), m.group(3))


def read_tail(path: Any, max_bytes: Any = LOG_TAIL_BYTES) -> Any:
    """Last lines of a text file; [] when it is missing or unreadable."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", errors="replace").splitlines()
    return lines[1:] if size > max_bytes and lines else lines  # the first line may be cut


def classify(message: Any) -> Any:
    for name, pat in INFRA_CLASSES:
        if pat.search(message):
            return name
    return None


def infra_errors(lines: Any, since: Any, until: Any = None) -> Any:
    """Counter of infrastructure error classes among WARNING+ log lines with since <= time < until."""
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


def read_run(path: Any) -> Any:
    """run.json as a dict with a numeric 'alive', or None (missing, malformed, clean exit)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError, ValueError:
        return None
    if not isinstance(data, dict):
        return None
    try:
        data["alive"] = float(data["alive"])
    except KeyError, TypeError, ValueError:
        return None
    return data


def planned_pids(data_dir: Any, log_lines: Any = ()) -> Any:
    """Pids of runs that were stopped on purpose: the live stop.request, the durable planned-stops.jsonl
    that stop.ps1 appends to, and the "previous run pid=N was stopped by" lines a later start logs."""
    pids = set()
    data_dir = Path(data_dir)
    for name in ("stop.request", PLANNED_FILE):
        try:
            text = (data_dir / name).read_text(encoding="utf-8-sig")
        except OSError:
            continue
        for chunk in text.splitlines():
            try:
                rec = json.loads(chunk)
                pids.add(int(rec["pid"]))
            except ValueError, KeyError, TypeError:
                continue
    for line in log_lines:
        m = STOPPED_LINE.search(line)
        if m:
            pids.add(int(m.group(1)))
    return pids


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


# ---------------------------------------------------------------- database signals


def connect(db: Any) -> Any:
    if isinstance(db, sqlite3.Connection):
        return db, False
    conn = sqlite3.connect(str(db), timeout=5)
    return conn, True


def ensure_schema(conn: Any) -> Any:
    conn.executescript(SCHEMA)
    conn.commit()


def tashkent_day(ts: Any) -> Any:
    return dt.datetime.fromtimestamp(ts, TASHKENT).date()


def day_bounds(day: Any) -> Any:
    start = dt.datetime(day.year, day.month, day.day, tzinfo=TASHKENT)
    return start.timestamp(), (start + dt.timedelta(days=1)).timestamp()


def _one(conn: Any, sql: Any, *args: Any) -> Any:
    try:
        return conn.execute(sql, args).fetchone()[0]
    except sqlite3.Error:
        return None  # a table that does not exist yet is "no data", not a crash


def cost_between(conn: Any, start: Any, end: Any) -> Any:
    return round(
        _one(conn, "SELECT coalesce(sum(cost), 0) FROM usage WHERE ts>=? AND ts<?", start, end)
        or 0.0,
        6,
    )


def replies_between(conn: Any, start: Any, end: Any, drafts_chat: Any = "me") -> Any:
    """Answers posted in groups (one per first_id, as tgsolver/stats.py counts them)."""
    return (
        _one(
            conn,
            "SELECT count(*) FROM (SELECT 1 FROM sent WHERE kind='reply' AND chat!=? GROUP BY chat, first_id "
            "HAVING min(created)>=? AND min(created)<?)",
            drafts_chat,
            start,
            end,
        )
        or 0
    )


def history_start(conn: Any) -> Any:
    """When the service first recorded anything: the oldest job or posted message."""
    vals = [
        v
        for v in (
            _one(conn, "SELECT min(created) FROM jobs"),
            _one(conn, "SELECT min(created) FROM sent"),
        )
        if v
    ]
    return min(vals) if vals else None


@dataclass
class Signals:
    now: float
    loop_age: float | None = None  # seconds since the loop was last alive; None = unknown
    loop_planned: bool = False  # the run was stopped on purpose
    infra: collections.Counter[Any] = field(default_factory=collections.Counter)
    unplanned: list[Any] = field(default_factory=list)  # Restart objects inside the restart window
    cost_today: float = 0.0
    replies_24h: int | None = None  # None = not enough history to judge


def collect(
    now: Any,
    data_dir: Any,
    conn: Any,
    th: Any = Thresholds(),
    drafts_chat: Any = "me",
    cycle_ts: Any = None,
) -> Any:
    """All five signals. Every source may be missing or damaged; a missing one yields 'unknown'."""
    data_dir = Path(data_dir)
    log_lines = read_tail(data_dir / "service.log")
    planned = planned_pids(data_dir, log_lines)
    run = read_run(data_dir / "run.json")
    sig = Signals(now=now)
    alive = cycle_ts if cycle_ts is not None else (run["alive"] if run else None)
    if alive is not None:
        sig.loop_age = max(0.0, now - alive)
        try:
            sig.loop_planned = bool(run) and int(run.get("pid")) in planned
        except TypeError, ValueError:
            pass
    sig.infra = infra_errors(log_lines, now - th.burst_window_s, now + 1)
    crash_lines = read_tail(data_dir / "crash.log", 64_000)
    sig.unplanned = [
        r
        for r in find_restarts(crash_lines, planned)
        if not r.planned and 0 <= now - r.started <= th.restart_window_s
    ]
    start, end = day_bounds(tashkent_day(now))
    sig.cost_today = cost_between(conn, start, end)
    first = history_start(conn)
    if first is not None and now - first >= th.no_replies_s:
        sig.replies_24h = replies_between(conn, now - th.no_replies_s, now + 1, drafts_chat)
    return sig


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
        ensure_schema(conn)

    def row(self, typ: Any) -> Any:
        r = self.conn.execute(
            "SELECT first_seen, last_sent, state FROM health_alerts WHERE type=?", (typ,)
        ).fetchone()
        return tuple(r) if r else (None, None, "ok")

    def _store(self, typ: Any, row: Any) -> Any:
        self.conn.execute(
            "INSERT OR REPLACE INTO health_alerts (type, first_seen, last_sent, state) VALUES (?,?,?,?)",
            (typ, *row),
        )
        self.conn.commit()

    def step(self, sig: Any, now: Any) -> Any:
        """Messages to send now. State changes that need no message are stored at once; the others only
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


def build_daily_report(
    db: Any, day: Any, drafts_chat: Any = "me", infra: Any = None, restarts: Any = None
) -> Any:
    """Markdown report for one Tashkent day (a datetime.date). Aggregates only: no message text, no
    people. `infra` (Counter of error classes) and `restarts` (list of Restart) come from the log files,
    which this function does not read; None leaves the line out. Counting rules follow tgsolver/stats.py
    (an answer = one `sent` reply per first_id outside drafts_chat; drafts = jobs whose outcome starts with
    'draft'); stats.compute itself is bound to "now" and cannot be asked for one past day."""
    conn, owned = connect(db)
    try:
        s, e = day_bounds(day)

        def q(sql: Any, *a: Any) -> Any:
            try:
                return conn.execute(sql, a).fetchall()
            except sqlite3.OperationalError:
                return []  # a table that does not exist yet: no data

        outcomes = q(
            "SELECT outcome, count(*) FROM jobs WHERE created>=? AND created<? GROUP BY outcome ORDER BY count(*) DESC, outcome",
            s,
            e,
        )
        jobs = sum(n for _, n in outcomes)
        drafts = sum(n for o, n in outcomes if (o or "").startswith("draft"))
        answers = q(
            "SELECT chat, max(deleted) FROM sent WHERE kind='reply' AND chat!=? GROUP BY chat, first_id "
            "HAVING min(created)>=? AND min(created)<?",
            drafts_chat,
            s,
            e,
        )
        removed = sum(1 for _, d in answers if d)
        questions = (
            q("SELECT count(*) FROM sent WHERE kind='question' AND created>=? AND created<?", s, e)
            or [(0,)]
        )[0][0]
        stages = q(
            "SELECT stage, count(*), coalesce(sum(cost), 0) FROM usage WHERE ts>=? AND ts<? GROUP BY stage "
            "ORDER BY sum(cost) DESC",
            s,
            e,
        )
        total_cost = sum(c for _, _, c in stages)
        per_chat: dict[Any, collections.Counter[Any]] = collections.defaultdict(
            lambda: collections.Counter()
        )
        for chat, n in q(
            "SELECT chat, count(*) FROM jobs WHERE created>=? AND created<? AND outcome!='ignored' GROUP BY chat",
            s,
            e,
        ):
            per_chat[chat]["jobs"] += n
        for chat, _ in answers:
            per_chat[chat]["answers"] += 1
        for chat, c in q(
            "SELECT chat, sum(cost) FROM usage WHERE ts>=? AND ts<? GROUP BY chat", s, e
        ):
            per_chat[chat]["cost"] += c or 0
        top = sorted(
            ((c, v) for c, v in per_chat.items() if c != drafts_chat),
            key=lambda kv: (-kv[1]["answers"], -kv[1]["jobs"], str(kv[0])),
        )[:5]
    finally:
        if owned:
            conn.close()
    L = [f"## tg-solver kunlik hisobot: {day.isoformat()} (Toshkent)", ""]
    L.append(
        f"- Ishlar: {jobs}"
        + (": " + ", ".join(f"{o} {n}" for o, n in outcomes[:8]) if outcomes else "")
    )
    L.append(f"- Javoblar (guruhga): {len(answers)} (o'chirilgan {removed})")
    L.append(f"- Qoralamalar: {drafts}")
    L.append(f"- Savollar: {questions}")
    L.append(
        f"- Xarajat: ${total_cost:.2f}"
        + (": " + ", ".join(f"{st} ${c:.2f}" for st, _, c in stages[:6]) if stages else "")
    )
    if infra is not None:
        L.append(
            "- Infratuzilma xatolari: "
            + (", ".join(f"{k} {v}" for k, v in infra.most_common()) if infra else "yo'q")
        )
    if restarts is not None:
        unplanned = sum(1 for r in restarts if not r.planned)
        L.append(f"- Qayta ishga tushishlar: {len(restarts)} (rejasiz {unplanned})")
    if top:
        L += ["", "Faol guruhlar:"]
        L += [
            f"- {_chat_label(c)}: javob {v['answers']}, ish {v['jobs']}, ${v['cost']:.2f}"
            for c, v in top
        ]
    return "\n".join(L)


# ---------------------------------------------------------------- the service-facing entry point


class Monitor:
    def __init__(
        self, data_dir: Any, db_path: Any, th: Any = Thresholds(), drafts_chat: Any = "me"
    ) -> None:
        self.data_dir, self.db_path, self.th, self.drafts_chat = (
            Path(data_dir),
            db_path,
            th,
            drafts_chat,
        )
        self.checked_at = None

    def _report_due(self, conn: Any, now: Any) -> Any:
        today = tashkent_day(now)
        if dt.datetime.fromtimestamp(now, TASHKENT).hour < self.th.report_hour:
            return None
        r = conn.execute("SELECT state FROM health_alerts WHERE type=?", (REPORT_TYPE,)).fetchone()
        yesterday = today - dt.timedelta(days=1)
        if r and r[0] and r[0] >= yesterday.isoformat():
            return None
        return yesterday

    def tick(self, now: Any = None, send: Any = None, cycle_ts: Any = None) -> Any:
        """Call once per poll. Returns the messages that were due (and sends each through `send(text)`
        when given). Throttled to one check per `check_every_s`. A message whose `send` raised is not
        recorded as sent, so it comes back on the next check."""
        now = time.time() if now is None else now
        if self.checked_at is not None and 0 <= now - self.checked_at < self.th.check_every_s:
            return []
        self.checked_at = now
        conn, owned = connect(self.db_path)
        out = []
        try:
            engine = AlertEngine(conn, self.th)
            sig = collect(now, self.data_dir, conn, self.th, self.drafts_chat, cycle_ts)
            todo: list[tuple[Any, Callable[..., Any]]] = [
                (p.text, lambda p=p: engine.commit(p)) for p in engine.step(sig, now)
            ]
            day = self._report_due(conn, now)
            if day is not None:
                s, e = day_bounds(day)
                lines = read_tail(self.data_dir / "service.log", 4_000_000)
                planned = planned_pids(self.data_dir, lines)
                restarts = [
                    r
                    for r in find_restarts(read_tail(self.data_dir / "crash.log", 64_000), planned)
                    if s <= r.started < e
                ]
                text = build_daily_report(
                    conn, day, self.drafts_chat, infra_errors(lines, s, e), restarts
                )
                mark: Callable[..., Any] = lambda d=day: (
                    conn.execute(
                        "INSERT OR REPLACE INTO health_alerts (type, first_seen, last_sent, state) "
                        "VALUES (?,?,?,?)",
                        (REPORT_TYPE, s, now, d.isoformat()),
                    ),
                    conn.commit(),
                )
                todo.append((text, mark))
            for text, done in todo:
                if send is not None:
                    try:
                        send(text)
                    except Exception:
                        continue
                done()
                out.append(text)
        finally:
            if owned:
                conn.close()
        return out


def tick(
    now: Any,
    send: Any = None,
    *,
    data_dir: Any,
    db_path: Any,
    th: Any = Thresholds(),
    drafts_chat: Any = "me",
    cycle_ts: Any = None,
) -> Any:
    """One-shot form of Monitor.tick (no throttling between calls)."""
    return Monitor(data_dir, db_path, th, drafts_chat).tick(now, send, cycle_ts)
