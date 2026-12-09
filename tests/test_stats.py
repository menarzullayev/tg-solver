"""Characterization of tgsolver.stats period parsing and number formatting.

The rest of stats needs a populated state.db and is not covered here."""

import datetime as dt

import pytest

from tgsolver.modules.storage.domain import stats_text


def test_empty_period_means_all_time():
    assert stats_text.parse_period("") is None
    assert stats_text.parse_period(None) is None
    assert stats_text.parse_period("   ") is None


def test_today_is_one_day_in_both_languages():
    assert stats_text.parse_period("bugun") == 1
    assert stats_text.parse_period(" TODAY ") == 1


def test_numbers_of_days_are_accepted_inside_the_range():
    assert stats_text.parse_period("7") == 7
    assert stats_text.parse_period("1") == 1
    assert stats_text.parse_period("3650") == 3650


@pytest.mark.parametrize("bad", ["0", "3651", "-1", "abc", "7.5"])
def test_outside_the_range_or_not_a_number_raises(bad):
    with pytest.raises(ValueError, match=bad.replace("-", r"\-").replace(".", r"\.")):
        stats_text.parse_period(bad)


def test_thousands_are_separated_by_a_space():
    assert stats_text._num(1234567) == "1 234 567"
    assert stats_text._num(12) == "12"


def test_since_all_time_is_the_epoch():
    assert stats_text._since(None) == 0.0


def test_since_one_day_is_local_midnight_today():
    # local midnight: the stats window counts local calendar days
    start = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)  # noqa: DTZ005
    assert stats_text._since(1) == start.timestamp()


def test_period_text_names_the_window():
    assert stats_text.period_text({"days": 1, "first": None}) == "bugun"
    assert stats_text.period_text({"days": 7, "first": None}) == "oxirgi 7 kun"
    assert stats_text.period_text({"days": None, "first": None}).startswith("boshidan (—)")
