"""Operations hooks (0007 PR3): each is off without its variable; probes answer on loopback only."""

import os
from http.client import HTTPConnection

import pytest

from tgsolver.modules.runtime.infrastructure import ops


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("TGS_PROBE_PORT", "HC_PING_KEY", "SENTRY_DSN"):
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


def test_a_busy_port_costs_the_probes_not_the_service(caplog: pytest.LogCaptureFixture) -> None:
    first = ops.start_probes(0, lambda: True)
    if first is None:
        raise AssertionError("probes did not start")
    try:
        _expect(ops.start_probes(first.server_address[1], lambda: True), None)
        _expect([r.levelname for r in caplog.records], ["ERROR"])
        _expect(_get(first.server_address[1], "/ready"), (200, "ready\n"))
    finally:
        first.shutdown()
        first.server_close()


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
        stdout = '{"SENTRY_DSN": "https://from-file@x/2", "HC_PING_KEY": "abc"}'

    def fake(argv: list[str], **kwargs: object) -> Done:
        calls.append(argv)
        return Done()

    monkeypatch.setattr(ops.subprocess, "run", fake)
    _expect(ops.load_secrets_file("secrets/x.enc.json"), ["HC_PING_KEY"])
    _expect(os.environ["SENTRY_DSN"], "https://from-env@x/1")
    _expect(calls[0][:4], ["sops", "--decrypt", "--output-type", "json"])


def test_failed_decrypt_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class Done:
        returncode = 1
        stdout = ""

    monkeypatch.setattr(ops.subprocess, "run", lambda *a, **k: Done())
    with pytest.raises(RuntimeError, match="could not decrypt"):
        ops.load_secrets_file("secrets/x.enc.json")
