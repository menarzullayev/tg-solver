"""Rewrites made while moving the output and command code keep their values (0007 L3 PR B)."""

import contextlib
import datetime as dt
import time
from pathlib import Path

import time_machine


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


def test_dict_enumerate_equals_the_comprehension() -> None:
    for pictures in ([], ["a"], ["a", "b", "c"], [b"x"] * 12):
        expected: dict = {}
        for i, p in enumerate(pictures, 1):
            expected[i] = p
        _expect(dict(enumerate(pictures, 1)), expected)


def test_suppress_equals_try_except_pass(tmp_path: Path) -> None:
    missing = tmp_path / "missing.txt"
    present = tmp_path / "present.txt"
    present.write_text("x", encoding="utf-8")
    for path in (missing, present):
        with contextlib.suppress(OSError):
            path.unlink()
    _expect(missing.exists() or present.exists(), False)


def test_local_date_text_is_unchanged_by_the_timezone_argument() -> None:
    for instant in ("2026-12-09 23:30:00", "2026-03-29 02:30:00", "2026-07-01 12:00:00"):
        with time_machine.travel(dt.datetime.fromisoformat(instant), tick=False):
            old = time.strftime("%d.%m.%Y")  # local time, the same as the naive now() before
            new = dt.datetime.now(dt.datetime.now().astimezone().tzinfo).strftime("%d.%m.%Y")
        _expect(new, old)


def test_send_gap_uses_the_group_slow_mode_plus_the_margin() -> None:
    from tgsolver.modules.telegram.infrastructure.outbox import OutboxMixin

    class Fake:
        def __init__(self) -> None:
            self.cfg = {}

        @staticmethod
        def group_rules(chat: object) -> dict:
            return {"slow": 10}

    gap = OutboxMixin.send_gap
    _expect(gap(Fake(), "@g"), 10 + 5)  # SLOW_MODE_MARGIN is 5 seconds
    Fake.group_rules = staticmethod(lambda chat: {"slow": 0})
    _expect(gap(Fake(), "@g"), 0)
