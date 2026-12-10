"""Operations hooks (0007 PR3). Each is off unless its environment variable is set, so a run
without them behaves exactly as before.

TGS_PROBE_PORT          loopback probes on 127.0.0.1: /health (process up), /ready (the
                        database answers and Telegram answered lately, health.Monitor.ready),
                        /metrics (tgs_ready 0|1). A non-number is an error, not "off".
HEALTHCHECKS_PING_URL   GET after each healthy poll cycle while /ready would say yes
                        (Healthchecks.io). Unset = no ping.
SENTRY_DSN              Sentry error reporting. Unset = Sentry off.
TGS_SECRETS_FILE        an sops-encrypted JSON file (secrets/*.enc.json, see .sops.yaml). Its keys
                        fill the environment for names not already set; a sops failure is an error.
                        Unset = off.
"""

import json
import logging
import os
import subprocess
import threading
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from tgsolver.modules.runtime.infrastructure.errors import init_error_reporting

log = logging.getLogger(__name__)


class _Server(ThreadingHTTPServer):
    def __init__(self, port: int, ready: Callable[[], bool]) -> None:
        super().__init__(("127.0.0.1", port), _Probe)
        self.ready = ready


class _Probe(BaseHTTPRequestHandler):
    server: _Server

    def do_GET(self) -> None:
        if self.path == "/health":
            code, body = 200, "ok\n"
        elif self.path == "/ready":
            code, body = (200, "ready\n") if self.server.ready() else (503, "not ready\n")
        elif self.path == "/metrics":
            code, body = 200, f"tgs_ready {int(self.server.ready())}\n"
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


def start_probes(port: int | None, ready: Callable[[], bool]) -> ThreadingHTTPServer | None:
    if port is None:
        return None
    server = _Server(port, ready)
    threading.Thread(target=server.serve_forever, name="probes", daemon=True).start()
    return server


def ping_healthchecks(url: str | None = None, ready: Callable[[], bool] = lambda: True) -> None:
    url = url if url is not None else os.environ.get("HEALTHCHECKS_PING_URL", "")
    if not url or not ready():
        return
    try:
        urllib.request.urlopen(url, timeout=10).close()  # noqa: S310 - the owner's own ping URL
    except OSError as e:
        log.warning("healthchecks ping failed: %s", e)


def start_sentry(dsn: str | None = None, transport: Any = None) -> bool:
    dsn = dsn if dsn is not None else os.environ.get("SENTRY_DSN", "")
    if not dsn:
        return False
    init_error_reporting(dsn, os.environ.get("SENTRY_ENVIRONMENT", "production"), transport)
    return True


def load_secrets_file(path: str | None = None) -> list[str]:
    """Fill environment variables from the sops file; a variable already set keeps its value.
    Returns the names that were filled. Values are never logged."""
    path = path if path is not None else os.environ.get("TGS_SECRETS_FILE", "")
    if not path:
        return []
    argv = ["sops", "--decrypt", "--output-type", "json", path]
    # no shell; the path is the owner's own setting
    done = subprocess.run(  # noqa: S603
        argv,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if done.returncode != 0:
        raise RuntimeError(f"sops could not decrypt {path} (exit {done.returncode})")
    filled = []
    for name, value in json.loads(done.stdout).items():
        if name not in os.environ and isinstance(value, str) and value:
            os.environ[name] = value
            filled.append(name)
    return filled
