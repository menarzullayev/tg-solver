"""User-facing texts from locales/<lang>/*.ftl (Fluent, 0007 PR3c). The bot answers in Uzbek.

Arguments are passed as text, so a number prints exactly as the code formatted it (1.0 stays 1.0).
Isolation marks are off: the replies must be the same characters as before the move.
"""

from functools import cache
from pathlib import Path

from fluent.runtime import FluentBundle, FluentResource, resolver

# fluent.runtime refuses arguments over 2500 characters: a long list would get no reply
resolver.MAX_PART_LENGTH = 1_000_000

# the repository root: this file sits two levels below it
LOCALES = Path(__file__).resolve().parents[2] / "locales"


@cache
def _bundle() -> FluentBundle:
    bundle = FluentBundle(["uz"], use_isolating=False)
    for path in sorted((LOCALES / "uz").glob("*.ftl")):
        bundle.add_resource(FluentResource(path.read_text(encoding="utf-8")))
    return bundle


def text(key: str, **args: object) -> str:
    bundle = _bundle()
    msg = bundle.get_message(key)
    if msg is None or msg.value is None:
        raise KeyError(key)  # a missing text is a bug: never reply with an empty message
    value, errors = bundle.format_pattern(msg.value, {k: str(v) for k, v in args.items()})
    if errors:
        raise ValueError(f"{key}: {errors}")
    return str(value)  # fluent.runtime types the result as str | FluentNone; it is text here
