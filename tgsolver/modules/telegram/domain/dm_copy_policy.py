"""The DM copy rules: opt-out words, error classes, pause and refusal limits (0007 L3 PR F)."""

import re
from typing import Any

PAUSE_SECONDS = 24 * 3600
REFUSAL_WINDOW, REFUSAL_LIMIT = 10, 5  # 5 refusals among the last 10 attempts pause the copies
GAP_SECONDS = 3.0  # politeness between two DMs (not a daily cap)
# a reply of the person that means "do not write to me": Uzbek (Latin), Russian, English
OPT_OUT = re.compile(
    r"(?<!\w)(stop|to['ʻ’`]?xtat\w*|toxtat\w*|yozmang\w*|menga\s+yozma\w*|bezovta\s+qil\w*|kerak\s+emas|"
    r"стоп|хватит|не\s+пиши\w*|не\s+беспокой\w*|отстань|отпис\w*|unsubscribe)(?!\w)",
    re.I,
)


def is_opt_out(text: Any) -> Any:
    """A short reply that means "stop writing to me".
    Long messages are questions or tasks, never an opt-out."""
    text = (text or "").strip()
    return 0 < len(text) <= 60 and OPT_OUT.search(text) is not None


def classify_error(text: Any) -> Any:
    """'flood' | 'blocked' | 'refused' | 'unknown' from the server's error text (RPC names)."""
    s = (text or "").upper()
    if (
        "PEER_FLOOD" in s
        or "FLOOD_WAIT" in s
        or "FLOODWAIT" in s
        or "FLOOD_PREMIUM_WAIT" in s
        or "SLOWMODE" in s
    ):
        return "flood"
    if "USER_IS_BLOCKED" in s:
        return "blocked"
    if any(
        k in s
        for k in (
            "PRIVACY",
            "USER_DEACTIVATED",
            "INPUT_USER_DEACTIVATED",
            "PEER_ID_INVALID",
            "USER_ID_INVALID",
            "USER_BOT",
            "CHAT_WRITE_FORBIDDEN",
            "USER_RESTRICTED",
            "CANNOT BE RESOLVED",
            "NOT FOUND",
        )
    ):
        return "refused"
    return "unknown"
