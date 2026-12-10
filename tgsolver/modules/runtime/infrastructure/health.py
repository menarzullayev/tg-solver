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
import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from tgsolver.modules.runtime.domain.health_rules import (
    LOG_TAIL_BYTES,
    PLANNED_FILE,
    REPORT_TYPE,
    STOPPED_LINE,
    TASHKENT,
    AlertEngine,
    Signals,
    Thresholds,
    _chat_label,
    day_bounds,
    find_restarts,
    infra_errors,
    tashkent_day,
)
from tgsolver.modules.storage.infrastructure.store import Store

log = logging.getLogger("tgsolver")
DEFAULT_THRESHOLDS = Thresholds()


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
    """Pids of runs that were stopped on purpose: the live stop.request, the durable
    planned-stops.jsonl
    that stop.ps1 appends to, and the "previous run pid=N was stopped by" lines a later start
    logs."""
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


# ---------------------------------------------------------------- database signals


def connect(db: Any) -> Any:
    """(store, owned): a Store is used as it is; a path opens one that the caller closes."""
    if isinstance(db, Store):
        return db, False
    return Store(db), True


def cost_between(store: Any, start: Any, end: Any) -> Any:
    return round(store.cost_between(start, end) or 0.0, 6)


def replies_between(store: Any, start: Any, end: Any, drafts_chat: Any = "me") -> Any:
    """Answers posted in groups (one per first_id, as tgsolver/stats.py counts them)."""
    return store.replies_between(start, end, drafts_chat) or 0


def history_start(store: Any) -> Any:
    """When the service first recorded anything: the oldest job or posted message."""
    return store.history_start()


def collect(
    now: Any,
    data_dir: Any,
    conn: Any,
    th: Any = DEFAULT_THRESHOLDS,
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


def build_daily_report(
    db: Any, day: Any, drafts_chat: Any = "me", infra: Any = None, restarts: Any = None
) -> Any:
    """Markdown report for one Tashkent day (a datetime.date). Aggregates only: no message text, no
    people. `infra` (Counter of error classes) and `restarts` (list of Restart) come from the log
    files,
    which this function does not read; None leaves the line out. Counting rules follow
    tgsolver/stats.py
    (an answer = one `sent` reply per first_id outside drafts_chat; drafts = jobs whose outcome
    starts with
    'draft'); stats.compute itself is bound to "now" and cannot be asked for one past day."""
    store, owned = connect(db)
    try:
        s, e = day_bounds(day)
        outcomes = store.outcome_counts(s, e)
        jobs = sum(n for _, n in outcomes)
        drafts = sum(n for o, n in outcomes if (o or "").startswith("draft"))
        answers = store.answer_rows(drafts_chat, s, e)
        removed = sum(1 for _, d in answers if d)
        questions = store.question_count(s, e) or 0
        stages = store.usage_stages(s, e)
        total_cost = sum(c for _, _, c in stages)
        per_chat: dict[Any, collections.Counter[Any]] = collections.defaultdict(
            lambda: collections.Counter()
        )
        for chat, n in store.jobs_per_chat(s, e):
            per_chat[chat]["jobs"] += n
        for chat, _ in answers:
            per_chat[chat]["answers"] += 1
        for chat, c in store.usage_cost_per_chat(s, e):
            per_chat[chat]["cost"] += c or 0
        top = sorted(
            ((c, v) for c, v in per_chat.items() if c != drafts_chat),
            key=lambda kv: (-kv[1]["answers"], -kv[1]["jobs"], str(kv[0])),
        )[:5]
    finally:
        if owned:
            store.close()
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
        self,
        data_dir: Any,
        db_path: Any,
        th: Any = DEFAULT_THRESHOLDS,
        drafts_chat: Any = "me",
        ping_store: Callable[[], None] | None = None,
        telegram_ok_at: Callable[[], float | None] = lambda: None,
    ) -> None:
        self.data_dir, self.db_path, self.th, self.drafts_chat = (
            Path(data_dir),
            db_path,
            th,
            drafts_chat,
        )
        self.checked_at = None
        self.ping_store, self.telegram_ok_at = ping_store, telegram_ok_at
        self._ready, self._ready_at = False, None
        self._ready_lock = threading.Lock()  # the probe threads and the service loop both ask
        self._ping: threading.Thread | None = None

    def ready(self, now: Any = None) -> bool:
        """Can the service work right now: the last successful Telegram call is recent and the state
        database answers. Decided once per `check_every_s`, whoever asks, so a hung loop is seen
        too."""
        with self._ready_lock:
            now = time.time() if now is None else now
            if self._ready_at is None or not 0 <= now - self._ready_at < self.th.check_every_s:
                self._ready_at = now
                ok_at = self.telegram_ok_at()
                telegram = ok_at is not None and now - ok_at < self.th.telegram_age_s
                database = self._store_answers()
                if self._ready != (telegram and database):
                    log.info("readiness: telegram=%s database=%s", telegram, database)
                self._ready = telegram and database
            return self._ready

    def _store_answers(self) -> bool:
        if self.ping_store is None or (self._ping is not None and self._ping.is_alive()):
            return False  # the previous question is still waiting: no second thread behind it
        ping, answered = self.ping_store, threading.Event()

        def ask() -> None:
            try:
                ping()
                answered.set()
            except Exception as e:
                log.warning("readiness: state database: %s", e)

        self._ping = threading.Thread(target=ask, name="readiness", daemon=True)
        self._ping.start()
        self._ping.join(self.th.db_answer_s)
        return answered.is_set()

    def _report_due(self, conn: Any, now: Any) -> Any:
        today = tashkent_day(now)
        if dt.datetime.fromtimestamp(now, TASHKENT).hour < self.th.report_hour:
            return None
        state = conn.alert_state(REPORT_TYPE)
        yesterday = today - dt.timedelta(days=1)
        if state and state >= yesterday.isoformat():
            return None
        return yesterday

    def tick(self, now: Any = None, send: Any = None, cycle_ts: Any = None) -> Any:
        """Call once per poll. Returns the messages that were due (and sends each through
        `send(text)`
        when given). Throttled to one check per `check_every_s`. A message whose `send` raised is
        not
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
                mark: Callable[..., Any] = lambda d=day: conn.alert_put(
                    REPORT_TYPE, (s, now, d.isoformat())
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
    th: Any = DEFAULT_THRESHOLDS,
    drafts_chat: Any = "me",
    cycle_ts: Any = None,
) -> Any:
    """One-shot form of Monitor.tick (no throttling between calls)."""
    return Monitor(data_dir, db_path, th, drafts_chat).tick(now, send, cycle_ts)
