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
import sqlite3
import threading
from dataclasses import dataclass
from typing import Any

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


class RetryDB:
    """One sqlite connection (WAL) guarded by one lock; safe to share between threads."""

    def __init__(self, path: Any) -> None:
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(
            str(path), timeout=30, check_same_thread=False, isolation_level=None
        )
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA busy_timeout=30000")
            ensure_schema(self.conn)

    def close(self) -> Any:
        with self.lock:
            self.conn.close()


def ensure_schema(conn: Any) -> Any:
    conn.execute("""CREATE TABLE IF NOT EXISTS retry_queue(
        chat, last_msg_id INTEGER, kind TEXT DEFAULT 'batch',
        first_failed REAL, attempts INTEGER, next_attempt REAL,
        last_error_class TEXT, status TEXT, last_error TEXT DEFAULT '', summarized INTEGER DEFAULT 0,
        PRIMARY KEY(chat, last_msg_id, kind))""")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS retry_queue_status ON retry_queue(status, next_attempt)"
    )
    conn.execute("CREATE TABLE IF NOT EXISTS retry_meta(k TEXT PRIMARY KEY, v REAL)")


def open_db(path: Any) -> Any:
    return RetryDB(path)


def _key(key: Any) -> Any:
    chat, last = key[0], key[1]
    return chat, int(last), (key[2] if len(key) > 2 else "batch")


def infra_delay(attempts: Any) -> Any:
    """Seconds to wait after the Nth consecutive infra failure (N >= 1)."""
    return INFRA_DELAYS[attempts - 1] if attempts <= len(INFRA_DELAYS) else INFRA_TAIL


def record_failure(db: Any, key: Any, error: Any, now: Any) -> Any:
    chat, last, kind = _key(key)
    cls = classify_error(error)
    with db.lock:
        c = db.conn
        c.execute("BEGIN IMMEDIATE")
        try:
            row = c.execute(
                "SELECT * FROM retry_queue WHERE chat=? AND last_msg_id=? AND kind=?",
                (chat, last, kind),
            ).fetchone()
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
            c.execute(
                """INSERT INTO retry_queue(chat,last_msg_id,kind,first_failed,attempts,next_attempt,
                           last_error_class,status,last_error,summarized) VALUES(?,?,?,?,?,?,?,?,?,0)
                         ON CONFLICT(chat,last_msg_id,kind) DO UPDATE SET first_failed=excluded.first_failed,
                           attempts=excluded.attempts, next_attempt=excluded.next_attempt,
                           last_error_class=excluded.last_error_class, status=excluded.status,
                           last_error=excluded.last_error, summarized=0""",
                (chat, last, kind, first, attempts, nxt, cls, status, text),
            )
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
    return dec


def due(db: Any, now: Any) -> Any:
    """Keys whose next attempt time has come. Pending infra items past the 2 h window turn stale first."""
    with db.lock:
        db.conn.execute(
            """UPDATE retry_queue SET status='stale', next_attempt=NULL, summarized=0
                           WHERE status='pending' AND last_error_class='infra' AND ?>first_failed+?""",
            (now, STALE_AFTER),
        )
        rows = db.conn.execute(
            """SELECT chat,last_msg_id,kind FROM retry_queue
                                  WHERE status='pending' AND next_attempt<=? ORDER BY next_attempt""",
            (now,),
        ).fetchall()
    return [
        (r["chat"], r["last_msg_id"])
        if r["kind"] == "batch"
        else (r["chat"], r["last_msg_id"], r["kind"])
        for r in rows
    ]


def mark_done(db: Any, key: Any) -> Any:
    """The job finished (or was handled elsewhere): idempotent."""
    chat, last, kind = _key(key)
    with db.lock:
        db.conn.execute(
            """UPDATE retry_queue SET status='done', next_attempt=NULL
                           WHERE chat=? AND last_msg_id=? AND kind=? AND status='pending'""",
            (chat, last, kind),
        )


def status_of(db: Any, key: Any) -> Any:
    chat, last, kind = _key(key)
    with db.lock:
        r = db.conn.execute(
            "SELECT status FROM retry_queue WHERE chat=? AND last_msg_id=? AND kind=?",
            (chat, last, kind),
        ).fetchone()
    return r["status"] if r else None


def summary_for_stale(db: Any, now: Any) -> Any:
    """One counts-only message for all items that went stale since the last summary (at most one per hour)."""
    with db.lock:
        db.conn.execute(
            """UPDATE retry_queue SET status='stale', next_attempt=NULL, summarized=0
                           WHERE status='pending' AND last_error_class='infra' AND ?>first_failed+?""",
            (now, STALE_AFTER),
        )
        last = db.conn.execute("SELECT v FROM retry_meta WHERE k='last_summary'").fetchone()
        if last is not None and now - last["v"] < SUMMARY_INTERVAL:
            return None
        r = db.conn.execute("""SELECT COUNT(*) n, COUNT(DISTINCT chat) chats FROM retry_queue
                               WHERE status='stale' AND summarized=0""").fetchone()
        if not r["n"]:
            return None
        db.conn.execute("UPDATE retry_queue SET summarized=1 WHERE status='stale' AND summarized=0")
        db.conn.execute("INSERT OR REPLACE INTO retry_meta(k,v) VALUES('last_summary',?)", (now,))
    return (
        f"Infratuzilma xatosi: {r['n']} ta so'rov {STALE_AFTER // 3600} soat davomida qayta urinishga "
        f"qaramay javobsiz qoldi ({r['chats']} ta chat). Ular eskirgan deb belgilandi."
    )
