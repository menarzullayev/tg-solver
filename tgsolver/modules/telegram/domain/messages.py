"""Telegram message facts used by the service: time and media kind."""

import re
from datetime import datetime
from typing import Any


def message_ts(m: Any) -> Any:
    return datetime.fromisoformat(m["date"]).timestamp()


IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def is_image(media: Any) -> Any:
    """A photo, or a picture sent as a file (document: name.png)."""
    media = (media or "").strip().lower()
    return media == "photo" or (media.startswith("document:") and media.endswith(IMAGE_EXTS))


BOT_SENDER = re.compile(r"\(@\w*bot\)", re.I)  # Telegram requires a bot's username to end in "bot"

SENDER_ID = re.compile(r"\[id=(-?\d+)\]\s*$")


def parse_sender(sender: str) -> Any:
    """'Name (@user) [id=123]' -> (123, 'Name (@user)')."""
    m = SENDER_ID.search(sender or "")
    if not m:
        return 0, (sender or "").strip()
    return int(m.group(1)), sender[: m.start()].strip()


def sender_of(message: dict[str, Any]) -> Any:
    """(sender id, display name) of a message from the Telegram server.
    Newer chigwell/telegram-mcp sends the id in its own "sender_id" field and only the
    name in "sender"; the older one writes "Name (@user) [id=123]". Both are read, the
    separate field first (2026-11-10)."""
    sid, name = parse_sender(message.get("sender", ""))
    raw = message.get("sender_id")
    try:
        return (int(raw) if raw is not None and str(raw).lstrip("-").isdigit() else sid), name
    except TypeError, ValueError:
        return sid, name
