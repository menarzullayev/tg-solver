"""Retry policy for the persistent queue: error classes, delays and decisions (DECISION-006).

Pure: no database, no clock. The queries that store the state live in
storage/infrastructure/retry.py.
"""

import re
from dataclasses import dataclass
from typing import Any

INFRA, CONTENT, PERMANENT, BUDGET, TIMEOUT = "infra", "content", "permanent", "budget", "timeout"
# (class, regex). Checked in this order: budget, timeout, permanent, infra, content.
# Anything unknown is content, so an unclassified failure keeps the old bounded behaviour
# and can never retry forever.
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
    """'infra' | 'content' | 'permanent' | 'budget' | 'timeout' for an exception or log text."""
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


def key_of(key: Any) -> Any:
    chat, last = key[0], key[1]
    return chat, int(last), (key[2] if len(key) > 2 else "batch")


def infra_delay(attempts: Any) -> Any:
    """Seconds to wait after the Nth consecutive infra failure (N >= 1)."""
    return INFRA_DELAYS[attempts - 1] if attempts <= len(INFRA_DELAYS) else INFRA_TAIL
