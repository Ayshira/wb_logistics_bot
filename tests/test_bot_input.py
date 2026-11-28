from datetime import date

import pytest

from bot.handlers import _has_allowed_dates, _parse_target_dates


def test_custom_period_dates_are_preserved_in_input_order():
    assert _parse_target_dates("2026-12-01, 2026-12-03", "custom_period") == [
        "2026-12-01",
        "2026-12-03",
    ]


def test_custom_period_rejects_reversed_dates():
    with pytest.raises(ValueError, match="раньше"):
        _parse_target_dates("2026-12-03, 2026-12-01", "custom_period")


def test_custom_period_requires_exactly_two_dates():
    with pytest.raises(ValueError, match="ровно две"):
        _parse_target_dates("2026-12-01", "custom_period")


def test_custom_dates_are_validated_and_deduplicated():
    assert _parse_target_dates(
        "2026-12-05; 2026-12-01, 2026-12-05", "custom_dates"
    ) == ["2026-12-01", "2026-12-05"]


def test_custom_dates_reject_invalid_date():
    with pytest.raises(ValueError, match="формате"):
        _parse_target_dates("not-a-date", "custom_dates")


def test_week_request_has_allowed_dates_with_72_hour_protection():
    assert _has_allowed_dates("week", [], True, today=date(2026, 11, 26))


def test_custom_dates_are_filtered_by_72_hour_protection():
    today = date(2026, 11, 26)
    assert not _has_allowed_dates("custom_dates", ["2026-11-29"], True, today)
    assert _has_allowed_dates("custom_dates", ["2026-11-29"], False, today)


def test_past_custom_period_is_not_accepted_as_searchable():
    assert not _has_allowed_dates(
        "custom_period",
        ["2026-11-20", "2026-11-22"],
        False,
        today=date(2026, 11, 26),
    )