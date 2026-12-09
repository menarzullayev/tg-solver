"""Deleting files the service no longer needs (owner decision of 2026-11-09).

Of the 355 MB in ~/.tg-solver, notebook pages were 196 MB (about 35 MB a day): each answer renders its
pages anew and nothing reads them after they are sent. The photo cache grew about 15 MB a day; a photo
needed again (a dispute, a reply to an old task) is downloaded from Telegram again. The owner chose to
keep both for one day. Only files directly in these two folders are touched: state.db, jobs, figures,
mirror copies and anything in a subfolder stay.
"""

import logging
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("tgsolver")
FOLDERS = {"handwrite": "keep_pages_hours", "media": "keep_media_hours"}
EVERY = 3600  # seconds between two passes


def prune(data: Path, cfg: dict[str, Any], now: Any = None) -> Any:
    """Delete files older than the configured hours; returns {folder: (files, bytes)} deleted."""
    now = time.time() if now is None else now
    done = {}
    for folder, key in FOLDERS.items():
        hours = cfg.get(key)
        root = Path(data) / folder
        if hours is None or not root.is_dir():
            continue
        cutoff = now - float(hours) * 3600
        files = size = 0
        for p in root.iterdir():
            try:
                if p.is_file() and p.stat().st_mtime < cutoff:
                    n = p.stat().st_size
                    p.unlink()
                    files, size = files + 1, size + n
            except OSError as e:  # in use or already gone: the next pass tries again
                log.warning("housekeeping: %s: %s", p.name, e)
        done[folder] = (files, size)
    if any(f for f, _ in done.values()):
        log.info(
            "housekeeping: deleted %s",
            ", ".join(f"{k} {f} files {s / 1e6:.1f} MB" for k, (f, s) in done.items()),
        )
    return done


class Pruner:
    """Runs prune() at most once an hour from the main loop, between two polls."""

    def __init__(self, data: Any, cfg: Any, every: Any = EVERY) -> None:
        self.data, self.cfg, self.every, self.last = data, cfg, every, 0.0

    def tick(self, now: Any = None) -> Any:
        now = time.time() if now is None else now
        if now - self.last < self.every:
            return None
        self.last = now
        return prune(self.data, self.cfg, now)
