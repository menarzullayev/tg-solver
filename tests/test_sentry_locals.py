"""A logged error reaches Sentry as one event with no text, name or token (0007 Sentry)."""

import json
import logging

import sentry_sdk
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from tgsolver.modules.runtime.infrastructure import ops

DSN = "https://public@o0.ingest.sentry.io/1"


class _Fake(Transport):
    """Keeps every envelope instead of sending it."""

    def __init__(self) -> None:
        super().__init__()
        self.envelopes: list[Envelope] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.envelopes.append(envelope)


def _values() -> tuple[str, str, str]:
    # built at run time, away from the raising frame: no source line carries the values
    text = "".join(["hello ", "student ", "about ", "the ", "problem"])
    name = "".join(["Ali", " ", "Valiyev"])
    token = "".join(["123456789", ":", "A" * 35])
    return text, name, token


def _raising(text: str, name: str, token: str) -> None:
    raise ValueError("boom")


def test_logged_error_reaches_sentry_once_without_locals() -> None:
    fake = _Fake()
    try:
        if not ops.start_sentry(DSN, transport=fake):
            raise AssertionError("start_sentry did not start Sentry")
        text, name, token = _values()
        try:
            _raising(text, name, token)
        except ValueError:
            logging.getLogger("tgsolver").exception("job failed")
        sentry_sdk.flush()
        events = [
            item.payload.json
            for env in fake.envelopes
            for item in env.items
            if item.type == "event"
        ]
        if len(events) != 1:
            raise AssertionError(f"expected one event, got {len(events)}")
        blob = json.dumps(events[0], ensure_ascii=False)
        for value in (text, name, token):
            if value in blob:
                raise AssertionError("a local value reached Sentry")
        error_types = [v["type"] for v in events[0]["exception"]["values"]]
        if "ValueError" not in error_types:
            raise AssertionError(f"ValueError missing from the event: {error_types}")
    finally:
        sentry_sdk.get_client().close()
