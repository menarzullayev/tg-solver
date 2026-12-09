"""The logging chain (0007 logging v1.9): JSON lines, masked secrets, tg-solver's handlers."""

import io
import json
import logging

import structlog

from tgsolver.modules.runtime.infrastructure.logging_setup import MASK, configure_logging


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


def _reset() -> None:
    structlog.reset_defaults()
    logging.getLogger().handlers[:] = []


def test_each_record_is_one_json_line_with_its_fields() -> None:
    _reset()
    buf = io.StringIO()
    configure_logging("INFO", log_format="json", stream=buf)
    structlog.get_logger("tgsolver.test").info("sent", user_id=7, msg_id=42)
    line = json.loads(buf.getvalue().strip().splitlines()[-1])
    _expect(line["event"], "sent")
    _expect(line["user_id"], 7)
    _expect(line["msg_id"], 42)


def test_secret_keys_are_masked() -> None:
    _reset()
    buf = io.StringIO()
    configure_logging("INFO", log_format="json", stream=buf)
    structlog.get_logger("tgsolver.test").info("hook", sentry_dsn="https://key@x/1", api_key="abc")
    line = json.loads(buf.getvalue().strip().splitlines()[-1])
    _expect(line["api_key"], MASK)
    _expect(line["sentry_dsn"], MASK)


def test_passed_handlers_receive_the_records() -> None:
    _reset()
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    configure_logging("INFO", log_format="json", handlers=[handler])
    logging.getLogger("tgsolver.test").warning("plain stdlib line")
    _expect("plain stdlib line" in buf.getvalue(), True)
    _expect(logging.getLogger().handlers, [handler])
