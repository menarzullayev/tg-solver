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

from tgsolver.modules.storage.domain import retry_policy as policy
from tgsolver.shared.db import Database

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


def record_failure(db: Any, key: Any, error: Any, now: Any) -> Any:
    chat, last, kind = policy.key_of(key)
    cls = policy.classify_error(error)
    pk = (retry_queue.c.chat == chat, retry_queue.c.last_msg_id == last, retry_queue.c.kind == kind)
    with db.transaction() as c:
        found = c.rows(select(retry_queue).where(*pk))
        row = found[0] if found else None
        if row is None or row["status"] != policy.PENDING:  # a new failure story for this key
            first, attempts = now, 0
        else:
            first, attempts = row["first_failed"], row["attempts"]
            if row["last_error_class"] != cls:
                attempts = 0  # the schedule of the new class starts over
        attempts += 1
        text = str(error)[:300]
        if cls in (policy.PERMANENT, policy.BUDGET):
            dec, status, nxt = policy.Decision("drop", None, cls), policy.DROPPED, None
        elif cls == policy.TIMEOUT:
            if attempts >= policy.LLM_TIMEOUT_MAX_ATTEMPTS:
                dec, status, nxt = policy.Decision("drop", None, cls), policy.DROPPED, None
            else:
                nxt = now + policy.LLM_TIMEOUT_DELAY
                dec, status = policy.Decision("retry_at", nxt, cls), policy.PENDING
        elif cls == policy.CONTENT:
            if attempts >= policy.CONTENT_MAX_ATTEMPTS:
                dec, status, nxt = policy.Decision("drop", None, cls), policy.DROPPED, None
            else:
                dec, status, nxt = policy.Decision("retry_at", now, cls), policy.PENDING, now
        else:
            deadline = first + policy.STALE_AFTER
            if now >= deadline:
                dec, status, nxt = policy.Decision("stale", None, cls), policy.STALE, None
            else:
                nxt = min(now + policy.infra_delay(attempts), deadline)
                dec, status = policy.Decision("retry_at", nxt, cls), policy.PENDING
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
            .where(retry_queue.c.status == policy.PENDING, retry_queue.c.next_attempt <= now)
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
            retry_queue.c.status == policy.PENDING,
            retry_queue.c.last_error_class == "infra",
            literal(now) > retry_queue.c.first_failed + policy.STALE_AFTER,
        )
        .values(status=policy.STALE, next_attempt=None, summarized=0)
    )


def mark_done(db: Any, key: Any) -> Any:
    """The job finished (or was handled elsewhere): idempotent."""
    chat, last, kind = policy.key_of(key)
    with db.transaction() as c:
        c.run(
            update(retry_queue)
            .where(
                retry_queue.c.chat == chat,
                retry_queue.c.last_msg_id == last,
                retry_queue.c.kind == kind,
                retry_queue.c.status == policy.PENDING,
            )
            .values(status=policy.DONE, next_attempt=None)
        )


def status_of(db: Any, key: Any) -> Any:
    chat, last, kind = policy.key_of(key)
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
        if last and now - last[0]["v"] < policy.SUMMARY_INTERVAL:
            return None
        stale = retry_queue.c.status == policy.STALE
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
        f"Infratuzilma xatosi: {r['n']} ta so'rov {policy.STALE_AFTER // 3600} soat davomida qayta urinishga "
        f"qaramay javobsiz qoldi ({r['chats']} ta chat). Ular eskirgan deb belgilandi."
    )


class SqlRetryQueue:
    """The retry queue as the scheduler sees it (RetryPort): the functions above, called by name."""

    def open_db(self, path: Any) -> Any:
        return open_db(path)

    def record_failure(self, db: Any, key: Any, error: Any, now: Any) -> Any:
        return record_failure(db, key, error, now)

    def due(self, db: Any, now: Any) -> Any:
        return due(db, now)

    def mark_done(self, db: Any, key: Any) -> Any:
        return mark_done(db, key)

    def status_of(self, db: Any, key: Any) -> Any:
        return status_of(db, key)

    def attempts_of(self, db: Any, chat: Any, last_id: Any) -> Any:
        return attempts_of(db, chat, last_id)

    def summary_for_stale(self, db: Any, now: Any) -> Any:
        return summary_for_stale(db, now)
