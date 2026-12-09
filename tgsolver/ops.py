"""Operations hooks (0007 PR3). Each is off unless its environment variable is set, so a run
without them behaves exactly as before.

TGS_PROBE_PORT          loopback probes on 127.0.0.1: /health (process up), /ready (a poll cycle
                        finished), /metrics (tgs_ready 0|1). A non-number is an error, not "off".
HEALTHCHECKS_PING_URL   GET after each healthy poll cycle (Healthchecks.io). Unset = no ping.
SENTRY_DSN              Sentry error reporting. Unset = Sentry off.
"""

import logging
import os
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import sentry_sdk

log = logging.getLogger(__name__)
ready = threading.Event()  # set by the service loop after a poll cycle finished without failure


class _Probe(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/health":
            code, body = 200, "ok\n"
        elif self.path == "/ready":
            code, body = (200, "ready\n") if ready.is_set() else (503, "not ready\n")
        elif self.path == "/metrics":
            code, body = 200, f"tgs_ready {int(ready.is_set())}\n"
        else:
            code, body = 404, "not found\n"
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:  # the service log is the log; no access lines
        return


def probe_port_from_env() -> int | None:
    raw = os.environ.get("TGS_PROBE_PORT", "").strip()
    if not raw:
        return None
    return int(raw)  # ValueError on a typo: a probe that silently stays off is worse than a crash


def start_probes(port: int | None) -> ThreadingHTTPServer | None:
    if port is None:
        return None
    server = ThreadingHTTPServer(("127.0.0.1", port), _Probe)
    threading.Thread(target=server.serve_forever, name="probes", daemon=True).start()
    return server


def ping_healthchecks(url: str | None = None) -> None:
    url = url if url is not None else os.environ.get("HEALTHCHECKS_PING_URL", "")
    if not url:
        return
    try:
        urllib.request.urlopen(url, timeout=10).close()  # noqa: S310 - the owner's own ping URL
    except OSError as e:
        log.warning("healthchecks ping failed: %s", e)


def start_sentry(dsn: str | None = None) -> bool:
    dsn = dsn if dsn is not None else os.environ.get("SENTRY_DSN", "")
    if not dsn:
        return False
    sentry_sdk.init(dsn=dsn, traces_sample_rate=0)
    return True
