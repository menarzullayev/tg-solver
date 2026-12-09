"""Telegram message facts used by the service: time and media kind."""

from datetime import datetime
from typing import Any


def message_ts(m: Any) -> Any:
    return datetime.fromisoformat(m["date"]).timestamp()


IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def is_image(media: Any) -> Any:
    """A photo, or a picture sent as a file (document: name.png)."""
    media = (media or "").strip().lower()
    return media == "photo" or (media.startswith("document:") and media.endswith(IMAGE_EXTS))
