"""Period parsing and the ``as_of`` resolution rule."""
from __future__ import annotations

from datetime import datetime

import pytest

from app.core.errors import ValidationFailed
from app.core.period import parse_period, resolve_as_of

NOW = datetime(2026, 10, 15, 12, 0, 0)


def test_month_window():
    period = parse_period("2026-10", NOW)
    assert period.label == "2026-10"
    assert period.start == datetime(2026, 10, 1)
    assert period.end == datetime(2026, 11, 1)


def test_december_month_rolls_to_next_year():
    period = parse_period("2026-12", NOW)
    assert period.start == datetime(2026, 12, 1)
    assert period.end == datetime(2027, 1, 1)


def test_default_period_is_the_running_month():
    period = parse_period(None, NOW)
    assert period.label == "2026-10"
    assert period.start == datetime(2026, 10, 1)


def test_iso_week_window():
    period = parse_period("2026-W42", NOW)
    assert period.start == datetime(2026, 10, 12)
    assert period.end == datetime(2026, 10, 19)


def test_quarter_window():
    period = parse_period("2026-Q4", NOW)
    assert period.start == datetime(2026, 10, 1)
    assert period.end == datetime(2027, 1, 1)


def test_explicit_range_is_inclusive_on_both_ends():
    period = parse_period("2026-10-01..2026-10-07", NOW)
    assert period.start == datetime(2026, 10, 1)
    assert period.end == datetime(2026, 10, 8)


@pytest.mark.parametrize("raw", ["2026-13", "2026-W60", "2026-Q5", "nonsense", "2026-10-05..2026-10-01"])
def test_bad_periods_raise(raw):
    with pytest.raises(ValidationFailed):
        parse_period(raw, NOW)


def test_as_of_is_now_inside_the_window():
    assert resolve_as_of(parse_period("2026-10", NOW), NOW) == NOW


def test_as_of_is_window_end_for_closed_windows():
    later = datetime(2026, 12, 1, 0, 0, 0)
    assert resolve_as_of(parse_period("2026-10", later), later) == datetime(2026, 11, 1)


def test_as_of_is_window_start_for_future_windows():
    assert resolve_as_of(parse_period("2026-12", NOW), NOW) == datetime(2026, 12, 1)
