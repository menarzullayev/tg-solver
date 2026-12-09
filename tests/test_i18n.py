"""Fluent texts (0007 PR3c): all languages share the keys, replies are exact, a gap is an error."""

import re
from pathlib import Path

import pytest

from tgsolver import i18n

LOCALES = Path(__file__).resolve().parent.parent / "locales"


def _keys(lang: str) -> set[str]:
    found: set[str] = set()
    for path in (LOCALES / lang).glob("*.ftl"):
        found |= set(re.findall(r"^([a-z][a-z0-9-]*) =", path.read_text(encoding="utf-8"), re.M))
    return found


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


def test_every_language_has_the_same_keys() -> None:
    uz = _keys("uz")
    _expect(_keys("ru"), uz)
    _expect(_keys("en"), uz)
    _expect(len(uz) > 30, True)


def test_replies_are_the_same_characters_as_before() -> None:
    _expect(i18n.text("control-resumed", count=3), "Davom etdi. Navbatda 3 ta xabar.")
    _expect(i18n.text("control-conf", value=str(1.0)), "Ishonch chegarasi: 1.0")
    _expect(i18n.text("control-live-off"), "Qoralama rejimi: javoblar faqat sizga keladi.")
    _expect("\u2068" in i18n.text("control-add-usage"), False)  # no isolation marks


def test_missing_key_is_an_error_not_an_empty_reply() -> None:
    with pytest.raises(KeyError):
        i18n.text("control-no-such-key")
