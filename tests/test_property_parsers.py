"""Property tests for the input parsers (0008.83): each property holds for every generated input.

A failing example is shown by hypothesis.
"""

import string

from hypothesis import given
from hypothesis import strategies as st

from tgsolver.modules.storage.domain import stats_text
from tgsolver.modules.storage.infrastructure.store import parse_sender
from tgsolver.modules.telegram.domain.control_policy import (
    GROUP_COMMANDS,
    MAX_ARG_CHARS,
    ME_COMMANDS,
    parse_command,
)
from tgsolver.modules.telegram.infrastructure.control import chat_name

KNOWN = GROUP_COMMANDS | ME_COMMANDS
NAME_RE = st.from_regex(r"[A-Za-z][A-Za-z0-9_]{3,31}", fullmatch=True)


def _expect(actual: object, expected: object) -> None:
    if actual != expected:  # explicit raise, not assert: the S101 rule stays unexempted here
        raise AssertionError(f"{actual!r} != {expected!r}")


@given(st.text())
def test_parse_command_only_returns_known_commands(text: str) -> None:
    got = parse_command(text)
    if got is None:
        return
    name, arg = got
    _expect(name in KNOWN, True)
    _expect(name == name.lower(), True)
    _expect(len(arg) <= MAX_ARG_CHARS, True)


@given(st.sampled_from(sorted(KNOWN)), st.text(alphabet=string.ascii_letters, max_size=8))
def test_a_known_command_word_parses_to_its_name(name: str, word: str) -> None:
    got = parse_command(f".{name} {word}")
    _expect(got is not None, True)
    _expect(got[0], name)


@given(NAME_RE)
def test_chat_name_reads_every_link_form(name: str) -> None:
    _expect(chat_name(f"@{name}"), name)
    _expect(chat_name(f"t.me/{name}"), name)
    _expect(chat_name(f"https://t.me/{name}/12"), name)


@given(st.text())
def test_chat_name_is_a_valid_username_or_none(raw: str) -> None:
    got = chat_name(raw)
    if got is not None:
        _expect(len(got) >= 4 and len(got) <= 32, True)
        _expect(got[0].isascii() and got[0].isalpha(), True)


@given(st.integers(min_value=1, max_value=3650))
def test_period_accepts_1_to_3650_days(days: int) -> None:
    _expect(stats_text.parse_period(str(days)), days)


@given(st.integers(min_value=3651, max_value=10**9))
def test_period_rejects_more_than_3650_days(days: int) -> None:
    try:
        stats_text.parse_period(str(days))
    except ValueError:
        return
    raise AssertionError(f"{days} days accepted")


@given(
    st.integers(min_value=0, max_value=10**12),
    st.text(string.ascii_letters, min_size=1, max_size=20),
)
def test_sender_id_is_read_from_the_id_tag(sid: int, name: str) -> None:
    got_id, got_name = parse_sender(f"{name} [id={sid}]")
    _expect(got_id, sid)
    _expect(got_name, name)
