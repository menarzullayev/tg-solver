"""Persistent retry queue with error classification (DECISION-006 R1, T1).

Replaces the in-memory ``attempts`` dict of the service: state survives restarts.

Error classes (see PATTERNS):
  infra     the platform failed, not the task: retry 1, 3, 10, 30 min, then every 30 min
            until STALE_AFTER (2 h) since the first failure, then status 'stale'.
  content   the model could not produce a usable answer: old behaviour, CONTENT_MAX_ATTEMPTS
            tries (next poll), then drop to draft.
  permanent chat removed / message deleted: never retried.
  timeout   a `claude -p` call ran into its own time limit (solve 300 s, verify 180 s): a task that heavy usually times
            out again (M1: one task timed out on all three arms), and each try holds a worker for the whole limit.
            LLM_TIMEOUT_MAX_ATTEMPTS tries in all (first run + one retry after LLM_TIMEOUT_DELAY), then dropped and
            reported once. Transport timeouts (MCP "timed out after", GEN-TIMEOUT) stay infra.
  budget    the call hit its --max-budget-usd cap: the task is too expensive for the guard, so a retry would
            burn the same cap again (measured: one task cost $1.15 and $1.43 in two runs). Never retried,
            dropped at once (the owner gets the usual failure notice).

API (all functions take the handle returned by open_db):
  record_failure(db, key, error, now) -> Decision(action, when, error_class)
  due(db, now)                        -> list of keys ready for another attempt
  mark_done(db, key)
  summary_for_stale(db, now)          -> one counts-only text for the newly stale items, or None

A key is (chat, last_msg_id) or (chat, last_msg_id, kind); kind defaults to "batch".
Times are epoch seconds (float) passed in by the caller, so tests need no clock.
"""

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import (
    Column,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    delete,
    distinct,
    func,
    insert,
    literal,
    select,
    update,
)

from tgsolver.db import Database

INFRA, CONTENT, PERMANENT, BUDGET, TIMEOUT = "infra", "content", "permanent", "budget", "timeout"

# (class, regex). Checked in this order: budget, timeout, permanent, infra, content; anything unknown is content,
# so an unclassified failure keeps the old bounded behaviour and can never retry forever.
PATTERNS = [
    (BUDGET, r"budget exceeded|error_max_budget|maximum budget|budget_exhausted"),
    (TIMEOUT, r"\b(opus|sonnet|haiku|claude)\b[^\n:]*: timeout after \d+(\.\d+)?\s*s"),
    (
        PERMANENT,
        r"chat not found|peer id invalid|CHANNEL_PRIVATE|USER_BANNED_IN_CHANNEL"
        r"|(kicked|banned|removed) from (the )?(group|chat|channel)|chat (was )?(deleted|removed)"
        r"|message (was )?deleted|message to (reply|be replied)[a-z ]* not found"
        r"|MESSAGE_ID_INVALID|message not found"
        r"|api key rejected|credit balance is too low",
    ),
    (
        INFRA,
        r"not readable by this service|server closed the connection|timed out|GEN-TIMEOUT"
        r"|rate limit|flood[ _]?wait|WinError|connection (was )?(reset|refused|aborted)"
        r"|shared server restarted|temporarily unavailable"
        r"|service unavailable|overloaded|ConnectionError|BrokenPipe",
    ),
    (
        CONTENT,
        r"draft_cannot_solve|cannot[_ ]solve|no solution|did not return a solution"
        r"|schema|structured_output|invalid json|not valid json|empty (answer|result|message)",
    ),
]
_COMPILED = [(c, re.compile(p, re.I)) for c, p in PATTERNS]

INFRA_DELAYS = (60, 180, 600, 1800)  # after failure 1, 2, 3, 4; later failures: INFRA_TAIL
INFRA_TAIL = 1800
STALE_AFTER = 7200  # seconds since first_failed
CONTENT_MAX_ATTEMPTS = 3
LLM_TIMEOUT_MAX_ATTEMPTS = 2  # first run + ONE retry (owner's decision 2026-11-17)
LLM_TIMEOUT_DELAY = 180  # seconds before that retry
SUMMARY_INTERVAL = 3600  # at most one stale summary per hour

PENDING, DONE, DROPPED, STALE = "pending", "done", "dropped", "stale"


def classify_error(exc_or_text: Any) -> Any:
    """'infra' | 'content' | 'permanent' | 'budget' | 'timeout' for an exception or a log/error text."""
    if isinstance(exc_or_text, BaseException):
        text = f"{type(exc_or_text).__name__}: {exc_or_text}"
        if isinstance(exc_or_text, (TimeoutError, ConnectionError)):
            text += " timed out"  # builtin transport errors are infrastructure
    else:
        text = str(exc_or_text or "")
    for cls, rx in _COMPILED:
        if rx.search(text):
            return cls
    return CONTENT


@dataclass(frozen=True)
class Decision:
    action: str  # 'retry_at' | 'drop' | 'stale'
    when: float | None = None  # epoch seconds of the next attempt (retry_at only)
    error_class: str = CONTENT


metadata = MetaData()
retry_queue = Table(
    "retry_queue",
    metadata,
    Column("chat", String(255), primary_key=True),
    Column("last_msg_id", Integer, primary_key=True),
    Column("kind", String(64), primary_key=True, server_default="batch"),
    Column("first_failed", Float),
    Column("attempts", Integer),
    Column("next_attempt", Float),
    Column("last_error_class", Text),
    Column("status", String(32)),
    Column(
        "last_error", Text
    ),  # no default: MySQL forbids defaults on TEXT; record_failure always sets it
    Column("summarized", Integer, server_default="0"),
)
Index("retry_queue_status", retry_queue.c.status, retry_queue.c.next_attempt)
retry_meta = Table(
    "retry_meta",
    metadata,
    Column("k", String(255), primary_key=True),
    Column("v", Float),
)


def open_db(path: Any) -> Any:
    """The retry queue in its own database (WAL); one lock and one transaction at a time (Database)."""
    return Database(path, metadata, wal=True)


def _key(key: Any) -> Any:
    chat, last = key[0], key[1]
    return chat, int(last), (key[2] if len(key) > 2 else "batch")


def infra_delay(attempts: Any) -> Any:
    """Seconds to wait after the Nth consecutive infra failure (N >= 1)."""
    return INFRA_DELAYS[attempts - 1] if attempts <= len(INFRA_DELAYS) else INFRA_TAIL


def record_failure(db: Any, key: Any, error: Any, now: Any) -> Any:
    chat, last, kind = _key(key)
    cls = classify_error(error)
    pk = (retry_queue.c.chat == chat, retry_queue.c.last_msg_id == last, retry_queue.c.kind == kind)
    with db.transaction() as c:
        found = c.rows(select(retry_queue).where(*pk))
        row = found[0] if found else None
        if row is None or row["status"] != PENDING:  # a new failure story for this key
            first, attempts = now, 0
        else:
            first, attempts = row["first_failed"], row["attempts"]
            if row["last_error_class"] != cls:
                attempts = 0  # the schedule of the new class starts over
        attempts += 1
        text = str(error)[:300]
        if cls in (PERMANENT, BUDGET):
            dec, status, nxt = Decision("drop", None, cls), DROPPED, None
        elif cls == TIMEOUT:
            if attempts >= LLM_TIMEOUT_MAX_ATTEMPTS:
                dec, status, nxt = Decision("drop", None, cls), DROPPED, None
            else:
                nxt = now + LLM_TIMEOUT_DELAY
                dec, status = Decision("retry_at", nxt, cls), PENDING
        elif cls == CONTENT:
            if attempts >= CONTENT_MAX_ATTEMPTS:
                dec, status, nxt = Decision("drop", None, cls), DROPPED, None
            else:
                dec, status, nxt = Decision("retry_at", now, cls), PENDING, now
        else:
            deadline = first + STALE_AFTER
            if now >= deadline:
                dec, status, nxt = Decision("stale", None, cls), STALE, None
            else:
                nxt = min(now + infra_delay(attempts), deadline)
                dec, status = Decision("retry_at", nxt, cls), PENDING
        values = {
            "first_failed": first,
            "attempts": attempts,
            "next_attempt": nxt,
            "last_error_class": cls,
            "status": status,
            "last_error": text,
            "summarized": 0,
        }
        if row is None:
            c.run(insert(retry_queue).values(chat=chat, last_msg_id=last, kind=kind, **values))
        else:
            c.run(update(retry_queue).where(*pk).values(**values))
    return dec


def due(db: Any, now: Any) -> Any:
    """Keys whose next attempt time has come. Pending infra items past the 2 h window turn stale first."""
    with db.transaction() as c:
        _turn_stale(c, now)
        rows = c.rows(
            select(retry_queue.c.chat, retry_queue.c.last_msg_id, retry_queue.c.kind)
            .where(retry_queue.c.status == PENDING, retry_queue.c.next_attempt <= now)
            .order_by(retry_queue.c.next_attempt)
        )
    return [
        (r["chat"], r["last_msg_id"])
        if r["kind"] == "batch"
        else (r["chat"], r["last_msg_id"], r["kind"])
        for r in rows
    ]


def _turn_stale(c: Any, now: Any) -> None:
    c.run(
        update(retry_queue)
        .where(
            retry_queue.c.status == PENDING,
            retry_queue.c.last_error_class == "infra",
            literal(now) > retry_queue.c.first_failed + STALE_AFTER,
        )
        .values(status=STALE, next_attempt=None, summarized=0)
    )


def mark_done(db: Any, key: Any) -> Any:
    """The job finished (or was handled elsewhere): idempotent."""
    chat, last, kind = _key(key)
    with db.transaction() as c:
        c.run(
            update(retry_queue)
            .where(
                retry_queue.c.chat == chat,
                retry_queue.c.last_msg_id == last,
                retry_queue.c.kind == kind,
                retry_queue.c.status == PENDING,
            )
            .values(status=DONE, next_attempt=None)
        )


def status_of(db: Any, key: Any) -> Any:
    chat, last, kind = _key(key)
    with db.transaction() as c:
        rows = c.rows(
            select(retry_queue.c.status).where(
                retry_queue.c.chat == chat,
                retry_queue.c.last_msg_id == last,
                retry_queue.c.kind == kind,
            )
        )
    return rows[0]["status"] if rows else None


def attempts_of(db: Any, chat: Any, last_id: Any) -> Any:
    """Attempts recorded for the batch whose last message is `last_id` (0 when none)."""
    with db.transaction() as c:
        rows = c.rows(
            select(retry_queue.c.attempts).where(
                retry_queue.c.chat == chat,
                retry_queue.c.last_msg_id == last_id,
                retry_queue.c.kind == "batch",
            )
        )
    return rows[0]["attempts"] if rows else 0


def summary_for_stale(db: Any, now: Any) -> Any:
    """One counts-only message for all items that went stale since the last summary (at most one per hour)."""
    with db.transaction() as c:
        _turn_stale(c, now)
        last = c.rows(select(retry_meta.c.v).where(retry_meta.c.k == "last_summary"))
        if last and now - last[0]["v"] < SUMMARY_INTERVAL:
            return None
        stale = retry_queue.c.status == STALE
        r = c.rows(
            select(
                func.count().label("n"),
                func.count(distinct(retry_queue.c.chat)).label("chats"),
            ).where(stale, retry_queue.c.summarized == 0)
        )[0]
        if not r["n"]:
            return None
        c.run(update(retry_queue).where(stale, retry_queue.c.summarized == 0).values(summarized=1))
        c.run(delete(retry_meta).where(retry_meta.c.k == "last_summary"))
        c.run(insert(retry_meta).values(k="last_summary", v=now))
    return (
        f"Infratuzilma xatosi: {r['n']} ta so'rov {STALE_AFTER // 3600} soat davomida qayta urinishga "
        f"qaramay javobsiz qoldi ({r['chats']} ta chat). Ular eskirgan deb belgilandi."
    )
