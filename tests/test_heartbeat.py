"""Heartbeat and readiness (0008.11b, 0008.11c): quiet nights, the database or Telegram down."""

import json
import logging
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
from tgsolver.modules.runtime.infrastructure import health, heartbeat, ops
from tgsolver.modules.telegram.domain.mcp_protocol import McpError, account_answered
from tgsolver.modules.telegram.infrastructure.mcp_client import McpClient

BASE = "https://hc-ping.com/KEY/tg-solver-service"


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


def _broken(*args: object, **kwargs: object) -> Any:
    raise McpError("server closed the connection")


def _server(get_me: object) -> Callable[..., Any]:
    """An MCP server whose Telegram side gives `get_me`; its own event log always answers."""

    def request(self: McpClient, conn: Any, method: str, params: Any, timeout: float) -> Any:
        out = get_me if params["name"] == "get_me" else {"events": [], "last_seq": 5, "boot": "b"}
        return {
            "content": [{"type": "text", "text": out if isinstance(out, str) else json.dumps(out)}]
        }

    return request


class _Closed:
    def close(self) -> None: ...


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every URL the service asked for, instead of a request."""
    urls: list[str] = []

    def urlopen(url: str, timeout: float) -> _Closed:
        urls.append(url)
        return _Closed()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return urls


Step = Callable[[service.Service, Callable[[], None], Callable[[], int]], None]


@pytest.fixture
def run_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[str, Step], None]]:
    """main() with its real loop, probes and readiness; only the Telegram server and the thread
    that counts the minutes are fakes. `step(svc, minute, ready)` runs as the first cycle:
    `minute()` is one tick with the arguments main() gave, `ready()` the status of /ready."""
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps(make_config(tmp_path / "data", poll_seconds=0)), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["service", "--config", str(cfg)])
    monkeypatch.setenv("TGS_PROBE_PORT", "0")
    monkeypatch.setattr(service.lifecycle.Lifecycle, "install", lambda self: None)
    monkeypatch.setattr(service.mirror, "start", lambda *a: None)
    monkeypatch.setattr(McpClient, "start", lambda self: None)
    monkeypatch.setattr(McpClient, "_request", _server({"ok": True, "data": {"id": 1}}))
    servers: list[Any] = []
    beats: list[Any] = []
    start_probes = ops.start_probes
    monkeypatch.setattr(ops, "start_probes", lambda *a: servers.append(start_probes(*a)))
    monkeypatch.setattr(heartbeat, "start", lambda *a: beats.append(a))

    def ready() -> int:
        conn = HTTPConnection("127.0.0.1", servers[0].server_address[1], timeout=5)
        try:
            conn.request("GET", "/ready")
            return conn.getresponse().status
        finally:
            conn.close()

    root = logging.getLogger()
    handlers = list(root.handlers)

    def run(key: str, step: Step) -> None:
        monkeypatch.setenv("HC_PING_KEY", key)

        failed: list[Exception] = []

        def cycle(svc: service.Service, wait: bool) -> None:
            try:
                step(svc, lambda: heartbeat.tick(*beats[0]), ready)
            except Exception as e:  # main() logs the error of a cycle and goes on: keep it
                failed.append(e)
            raise SystemExit

        monkeypatch.setattr(service.Service, "cycle", cycle)
        with pytest.raises(SystemExit):
            service.main()
        if failed:
            raise failed[0]

    yield run
    for server in servers:
        server.shutdown()
        server.server_close()
    for h in [h for h in root.handlers if h not in handlers]:
        root.removeHandler(h)
        h.close()


def test_no_key_and_get_me_works_is_ready_and_sends_nothing(
    sent: list[str], run_main: Callable[[str, Step], None]
) -> None:
    seen: list[int] = []

    def step(svc: service.Service, minute: Callable[[], None], ready: Callable[[], int]) -> None:
        seen.append(ready())  # nothing asked Telegram yet
        minute()
        seen.append(ready())

    run_main("", step)
    _expect(seen, [503, 200])
    _expect(sent, [])


def test_ten_quiet_minutes_are_ten_normal_pings(
    sent: list[str], run_main: Callable[[str, Step], None]
) -> None:
    with time_machine.travel("2026-12-10 01:00:00+00:00", tick=True) as clock:

        def step(
            svc: service.Service, minute: Callable[[], None], ready: Callable[[], int]
        ) -> None:
            for _ in range(10):
                minute()
                clock.shift(60)
            _expect(ready(), 200)

        run_main("KEY", step)
    _expect(sent, [f"{BASE}?create=1"] * 10)


def test_a_lost_database_is_a_fail_until_it_is_back(
    sent: list[str], run_main: Callable[[str, Step], None]
) -> None:
    def step(svc: service.Service, minute: Callable[[], None], ready: Callable[[], int]) -> None:
        with pytest.MonkeyPatch.context() as broken:
            broken.setattr(svc.store.db, "transaction", _broken)
            minute()
            _expect(ready(), 503)
        minute()
        _expect(ready(), 200)

    run_main("KEY", step)
    _expect(sent, [f"{BASE}/fail?create=1", f"{BASE}?create=1"])


def test_telegram_silent_for_five_minutes_is_a_fail(
    sent: list[str], run_main: Callable[[str, Step], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    with time_machine.travel("2026-12-10 01:00:00+00:00", tick=True) as clock:

        def step(
            svc: service.Service, minute: Callable[[], None], ready: Callable[[], int]
        ) -> None:
            minute()
            monkeypatch.setattr(McpClient, "_request", _broken)
            for _ in range(5):
                clock.shift(60)
                minute()
            _expect(ready(), 503)

        run_main("KEY", step)
    _expect(sent, [f"{BASE}?create=1"] * 5 + [f"{BASE}/fail?create=1"])


# how the server reports a failure: as a normal result, never with isError
FAILURES = [
    {
        "ok": False,
        "error": {
            "code": "CONNECTIONERROR",
            "type": "ConnectionError",
            "message": "Connection lost",
            "operation": "get_me",
        },
    },
    "Error: unknown session",
    "An error occurred (code: GEN-ERR-001).",
    "Rate limit exceeded (FloodWait): Telegram requires waiting 30 seconds before repeating this "
    "operation. Do NOT retry immediately (code: GEN-ERR-001).",
    "Rate limit exceeded (local FloodGate): the bucket is full; retry in 40 s. Nothing was sent.",
]


@pytest.mark.parametrize("events", [False, True], ids=["quiet", "events"])
@pytest.mark.parametrize("failure", FAILURES, ids=["structured", "session", "rpc", "flood", "gate"])
def test_a_failure_the_server_returns_as_a_result_is_a_fail_after_five_minutes(
    failure: object,
    events: bool,
    sent: list[str],
    run_main: Callable[[str, Step], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with time_machine.travel("2026-12-10 01:00:00+00:00", tick=True) as clock:

        def step(
            svc: service.Service, minute: Callable[[], None], ready: Callable[[], int]
        ) -> None:
            minute()
            monkeypatch.setattr(McpClient, "_request", _server(failure))
            _expect(svc.tg.call("get_me", {}), failure)  # callers still get the result as it is
            for _ in range(5):
                clock.shift(60)
                if events:  # the service loop goes on asking for events
                    svc.tg.call("wait_for_events", {"after_seq": 5})
                minute()
            _expect(ready(), 503)

        run_main("KEY", step)
    _expect(sent, [f"{BASE}?create=1"] * 5 + [f"{BASE}/fail?create=1"])


def test_the_older_server_s_account_counts_too() -> None:
    _expect(account_answered({"id": 1, "name": "A"}), True)
    _expect(account_answered({"ok": True, "data": {"id": 1}}), True)
    _expect(account_answered({"error": "x"}), False)


def test_the_thread_sends_start_and_the_first_ping_at_once(sent: list[str]) -> None:
    asked = threading.Event()

    def ready() -> bool:
        asked.set()
        return True

    pulses: list[int] = []
    # INTERVAL_S is the real minute here: the first tick must not wait for it
    stop = heartbeat.start("KEY", lambda: pulses.append(1), ready)
    _expect(asked.wait(5), True)
    stop.set()
    for t in threading.enumerate():
        if t.name == "heartbeat":
            t.join(5)
    _expect(pulses, [1])
    _expect(sent, [f"{BASE}/start?create=1", f"{BASE}?create=1"])


def test_a_failed_ping_never_logs_the_key(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(url: str, timeout: float) -> None:
        raise ValueError(f"bad url {url}")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    heartbeat.tick("SECRETKEY", lambda: None, lambda: True)
    _expect([r.getMessage() for r in caplog.records], ["heartbeat ping failed: ValueError"])
    _expect("SECRETKEY" in caplog.text, False)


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
    _expect(mon.ready(1060.0), False)
    _expect(len(asked), 1)
    release.set()
    if mon._ping is None:
        raise AssertionError("no question was asked")
    mon._ping.join(5)
    _expect(mon.ready(1120.0), True)
