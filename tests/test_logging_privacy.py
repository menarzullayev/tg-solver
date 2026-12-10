"""Logs carry user ids, not people's names or usernames (0007 logging v1.9, owner decision)."""

from pathlib import Path

import pytest
from test_mirror import FakeTg, msg

from tgsolver.modules.storage.infrastructure import mirror

NAME = "Ali Valiyev"
USERNAME = "@SecretAli_42"


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


def test_mirror_logs_a_user_id_and_never_a_name(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    tg = FakeTg(str(tmp_path))
    tg.resolve = {"data": {"id": 555000111, "first_name": NAME}}
    orig = tg.call

    def call(tool, args, timeout=120):  # the same stand-in as tests/test_mirror_live.py
        if tool == "resolve_username":
            tg.calls.append((tool, args))
            return tg.resolve
        return orig(tool, args, timeout)

    tg.call = call
    m = mirror.Mirror(
        [], str(tmp_path), tmp_path / "s.db", client=lambda s: tg, default_server="srv"
    )
    try:
        with caplog.at_level("DEBUG"):
            mirror.add_user(tmp_path, USERNAME, NAME)
            tg.msgs = [msg(1, f"{NAME} [id=555000111]", media="photo")]
            m.tick()
            mirror.remove_user(tmp_path, USERNAME)
            m.tick()
        text = caplog.text
        _expect(NAME in text, False)
        _expect(USERNAME in text, False)
        _expect("SecretAli" in text, False)
        _expect("555000111" in text, True)  # the id is logged
    finally:
        m.close()
