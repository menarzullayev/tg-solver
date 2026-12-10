"""Operations hooks (0007 PR3): each is off without its variable; probes answer on loopback only."""

import json
import logging
import os
import sys
import threading
import urllib.request
from collections.abc import Callable, Iterator
from http.client import HTTPConnection
from pathlib import Path
from typing import Any

import pytest
import time_machine
from wiring import make_config

from tgsolver import service
from tgsolver.modules.runtime.domain.health_rules import Thresholds
from tgsolver.modules.runtime.infrastructure import health, ops
from tgsolver.modules.telegram.domain.mcp_protocol import McpError
from tgsolver.modules.telegram.infrastructure.mcp_client import McpClient


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("TGS_PROBE_PORT", "HEALTHCHECKS_PING_URL", "SENTRY_DSN"):
        monkeypatch.delenv(name, raising=False)


def _get(port: int, path: str) -> tuple[int, str]:
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        return resp.status, resp.read().decode("utf-8")
    finally:
        conn.close()


def test_probes_are_off_without_the_variable() -> None:
    _expect(ops.probe_port_from_env(), None)
    _expect(ops.start_probes(None, lambda: True), None)


def test_probe_port_must_be_a_number(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TGS_PROBE_PORT", "eighty")
    with pytest.raises(ValueError, match="invalid literal"):
        ops.probe_port_from_env()


def test_probes_answer_on_loopback_and_track_readiness() -> None:
    ready = False
    server = ops.start_probes(0, lambda: ready)
    if server is None:
        raise AssertionError("probes did not start")
    try:
        _expect(server.server_address[0], "127.0.0.1")
        port = server.server_address[1]
        _expect(_get(port, "/health"), (200, "ok\n"))
        _expect(_get(port, "/ready"), (503, "not ready\n"))
        _expect(_get(port, "/metrics"), (200, "tgs_ready 0\n"))
        ready = True
        _expect(_get(port, "/ready"), (200, "ready\n"))
        _expect(_get(port, "/metrics"), (200, "tgs_ready 1\n"))
        _expect(_get(port, "/nope")[0], 404)
    finally:
        server.shutdown()
        server.server_close()


def test_healthchecks_ping_is_a_no_op_without_url(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("no request without a URL")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    ops.ping_healthchecks()


def test_healthchecks_failure_is_logged_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(*args: object, **kwargs: object) -> None:
        raise OSError("unreachable")

    monkeypatch.setattr(urllib.request, "urlopen", down)
    ops.ping_healthchecks("https://hc.example/ping")  # must not raise


def test_sentry_is_off_without_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("no init without a DSN")

    monkeypatch.setattr(ops, "init_error_reporting", boom)
    _expect(ops.start_sentry(), False)
    _expect(os.environ.get("SENTRY_DSN"), None)


def test_secrets_file_is_off_without_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("sops must not run without TGS_SECRETS_FILE")

    monkeypatch.setattr(ops.subprocess, "run", boom)
    _expect(ops.load_secrets_file(), [])


def test_secrets_fill_only_unset_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SENTRY_DSN", "https://from-env@x/1")
    calls: list[list[str]] = []

    class Done:
        returncode = 0
        stdout = '{"SENTRY_DSN": "https://from-file@x/2", "HEALTHCHECKS_PING_URL": "https://hc/x"}'

    def fake(argv: list[str], **kwargs: object) -> Done:
        calls.append(argv)
        return Done()

    monkeypatch.setattr(ops.subprocess, "run", fake)
    _expect(ops.load_secrets_file("secrets/x.enc.json"), ["HEALTHCHECKS_PING_URL"])
    _expect(os.environ["SENTRY_DSN"], "https://from-env@x/1")
    _expect(calls[0][:4], ["sops", "--decrypt", "--output-type", "json"])


def test_failed_decrypt_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class Done:
        returncode = 1
        stdout = ""

    monkeypatch.setattr(ops.subprocess, "run", lambda *a, **k: Done())
    with pytest.raises(RuntimeError, match="could not decrypt"):
        ops.load_secrets_file("secrets/x.enc.json")


def _broken(*args: object, **kwargs: object) -> Any:
    raise McpError("server closed the connection")


def test_ready_follows_the_database_and_telegram_while_the_service_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """main() with its real loop; only the Telegram server, the ping and the clock are fakes."""
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps(make_config(tmp_path / "data", poll_seconds=0)), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["service", "--config", str(cfg)])
    monkeypatch.setenv("TGS_PROBE_PORT", "0")
    monkeypatch.setenv("HEALTHCHECKS_PING_URL", "https://hc.example/ping")
    monkeypatch.setattr(service.lifecycle.Lifecycle, "install", lambda self: None)
    monkeypatch.setattr(service.mirror, "start", lambda *a: None)
    monkeypatch.setattr(service.Service, "health_tick", lambda self: [])
    monkeypatch.setattr(McpClient, "start", lambda self: None)

    def answer(*args: object) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": "{}"}]}

    monkeypatch.setattr(McpClient, "_request", answer)
    pings: list[str] = []

    class Closed:
        def close(self) -> None: ...

    def urlopen(url: str, timeout: float) -> Closed:
        pings.append(url)
        return Closed()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    servers: list[Any] = []
    start = ops.start_probes

    def start_probes(*args: Any) -> Any:
        servers.append(start(*args))
        return servers[-1]

    monkeypatch.setattr(ops, "start_probes", start_probes)
    broken_db = pytest.MonkeyPatch()
    seen: list[tuple[str, int, int]] = []

    def look(what: str) -> None:
        seen.append((what, _get(servers[0].server_address[1], "/ready")[0], len(pings)))

    with time_machine.travel("2026-12-10 12:00:00+00:00", tick=True) as clock:

        def poll(svc: service.Service) -> None:
            svc.tg.call("list_messages", {})

        def first(svc: service.Service) -> None:
            poll(svc)

        def database_lost(svc: service.Service) -> None:
            look("after a good cycle")
            broken_db.setattr(svc.store.db, "transaction", _broken)
            clock.shift(61)
            poll(svc)

        def database_back(svc: service.Service) -> None:
            look("database lost")
            broken_db.undo()
            clock.shift(61)
            poll(svc)

        def telegram_lost(svc: service.Service) -> None:
            look("database back")
            monkeypatch.setattr(McpClient, "_request", _broken)
            clock.shift(301)

        def stop(svc: service.Service) -> None:
            look("telegram silent for 5 minutes")
            raise SystemExit

        steps: Iterator[Callable[[service.Service], None]] = iter(
            [first, database_lost, database_back, telegram_lost, stop]
        )
        monkeypatch.setattr(service.Service, "cycle", lambda self, wait: next(steps)(self))
        root = logging.getLogger()
        handlers = list(root.handlers)
        try:
            with pytest.raises(SystemExit):
                service.main()
        finally:
            for server in servers:
                server.shutdown()
                server.server_close()
            for h in [h for h in root.handlers if h not in handlers]:
                root.removeHandler(h)
                h.close()
    _expect(
        seen,
        [
            ("after a good cycle", 200, 1),
            ("database lost", 503, 1),
            ("database back", 200, 2),
            ("telegram silent for 5 minutes", 503, 2),
        ],
    )


def test_a_database_that_hangs_is_not_ready_and_gets_one_question(tmp_path: Path) -> None:
    release, asked = threading.Event(), []

    def hang() -> None:
        asked.append(1)
        release.wait(30)

    mon = health.Monitor(
        tmp_path,
        tmp_path / "state.db",
        Thresholds(db_answer_s=0.05),
        ping_store=hang,
        telegram_ok_at=lambda: 1000.0,
    )
    _expect(mon.ready(1000.0), False)
    _expect(mon.ready(1061.0), False)
    _expect(len(asked), 1)
    release.set()
    if mon._ping is None:
        raise AssertionError("no question was asked")
    mon._ping.join(5)
    _expect(mon.ready(1090.0), False)  # decided once a minute
    _expect(mon.ready(1122.0), True)


def test_not_ready_before_telegram_answered_once(tmp_path: Path) -> None:
    mon = health.Monitor(tmp_path, tmp_path / "state.db", ping_store=lambda: None)
    _expect(mon.ready(), False)
