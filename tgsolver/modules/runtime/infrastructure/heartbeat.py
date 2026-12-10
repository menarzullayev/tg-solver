"""Healthchecks.io heartbeat (decisions 0008.11b, 0008.11c): one daemon thread of the service.

`/start` once, then every minute, the first time at once: a get_me call, so a quiet night keeps the
time of the last good Telegram call fresh, the readiness check, and one ping: plain while ready,
`/fail` when not. Without HC_PING_KEY the minute still runs (/ready needs it) and nothing is sent.
Set period 2 minutes and grace 3 minutes in the Healthchecks.io UI: a ping key cannot do it.
"""

import logging
import threading
import urllib.request
from collections.abc import Callable

log = logging.getLogger("tgsolver")

SLUG = "tg-solver-service"
INTERVAL_S = 60.0


def ping(key: str, signal: str = "") -> None:
    url = f"https://hc-ping.com/{key}/{SLUG}{signal}?create=1"
    try:
        urllib.request.urlopen(url, timeout=10).close()
    except Exception as e:  # the URL holds the key, and an error may quote it: log the type only
        log.warning("heartbeat ping failed: %s", type(e).__name__)


def tick(key: str, pulse: Callable[[], object], ready: Callable[[], bool]) -> None:
    try:
        pulse()
    except Exception as e:  # the time of the last good call stays old: ready() decides
        log.warning("heartbeat get_me failed: %s", type(e).__name__)
    ok = ready()
    if key:
        ping(key, "" if ok else "/fail")


def start(key: str, pulse: Callable[[], object], ready: Callable[[], bool]) -> threading.Event:
    """Start the thread; setting the returned event ends it."""
    stop = threading.Event()

    def run() -> None:
        if key:
            ping(key, "/start")
        while not stop.is_set():
            tick(key, pulse, ready)
            stop.wait(INTERVAL_S)

    threading.Thread(target=run, name="heartbeat", daemon=True).start()
    return stop
