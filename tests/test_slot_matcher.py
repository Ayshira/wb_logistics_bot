from datetime import date, datetime, timedelta

import pytest

from domain.slot_matcher import (
    DateMode,
    InvalidDateSelectionError,
    InvalidStatusTransitionError,
    RequestStatus,
    SlotCriteria,
    allowed_dates,
    can_transition,
    earliest_allowed_date,
    expand_candidate_dates,
    is_coefficient_ok,
    is_terminal,
    match_slots,
    select_best_slot,
    split_custom_dates_into_requests,
    transition_status,
)
from integrations.wb_client import AcceptanceSlot

TODAY = date(2026, 11, 26)


def _slot(d: date, coef: int, wh: str = "kazan", st: str = "box") -> AcceptanceSlot:
    return AcceptanceSlot(warehouse_id=wh, supply_type=st, slot_date=d, coefficient=coef)


def test_protection_72h_forbids_today_plus_three_days():
    assert earliest_allowed_date(TODAY, True) == TODAY + timedelta(days=4)
    assert earliest_allowed_date(TODAY, False) == TODAY


def test_week_mode_with_and_without_protection():
    off = allowed_dates(DateMode.WEEK, TODAY, protection_72h=False)
    assert len(off) == 7 and off[0] == TODAY and off[-1] == TODAY + timedelta(days=6)

    on = allowed_dates(DateMode.WEEK, TODAY, protection_72h=True)
    assert on == [TODAY + timedelta(days=i) for i in (4, 5, 6)]


def test_month_mode_is_30_days():
    off = allowed_dates(DateMode.MONTH, TODAY, protection_72h=False)
    assert len(off) == 30 and off[-1] == TODAY + timedelta(days=29)
    on = allowed_dates(DateMode.MONTH, TODAY, protection_72h=True)
    assert len(on) == 26 and on[0] == TODAY + timedelta(days=4)


def test_custom_period_inclusive_and_filtered_by_protection():
    period = [date(2026, 11, 28), date(2026, 12, 2)]
    assert len(expand_candidate_dates(DateMode.CUSTOM_PERIOD, TODAY, period)) == 5
    # today+4 = 2026-11-30
    assert allowed_dates(DateMode.CUSTOM_PERIOD, TODAY, True, period) == [
        date(2026, 11, 30),
        date(2026, 12, 1),
        date(2026, 12, 2),
    ]
    assert allowed_dates(DateMode.CUSTOM_PERIOD, TODAY, False, period)[0] == date(2026, 11, 28)


def test_custom_period_accepts_iso_strings_and_validates():
    assert len(expand_candidate_dates(DateMode.CUSTOM_PERIOD, TODAY, ["2026-12-01", "2026-12-03"])) == 3
    with pytest.raises(InvalidDateSelectionError):
        expand_candidate_dates(DateMode.CUSTOM_PERIOD, TODAY, [date(2026, 12, 3), date(2026, 12, 1)])
    with pytest.raises(InvalidDateSelectionError):
        expand_candidate_dates(DateMode.CUSTOM_PERIOD, TODAY, [date(2026, 12, 3)])
    with pytest.raises(InvalidDateSelectionError):
        expand_candidate_dates(DateMode.CUSTOM_PERIOD, TODAY, ["not-a-date", "2026-12-01"])


def test_custom_dates_one_date_one_autobooking():
    dates = split_custom_dates_into_requests(["2026-12-05", date(2026, 12, 1), "2026-12-05"])
    assert dates == [date(2026, 12, 1), date(2026, 12, 5)]
    with pytest.raises(InvalidDateSelectionError):
        split_custom_dates_into_requests([])


def test_custom_dates_filtering_and_empty():
    result = allowed_dates(DateMode.CUSTOM_DATES, TODAY, True, ["2026-11-27", "2026-12-10"])
    assert result == [date(2026, 12, 10)]
    with pytest.raises(InvalidDateSelectionError):
        allowed_dates(DateMode.CUSTOM_DATES, TODAY, True, [])


@pytest.mark.parametrize("mode", list(DateMode))
def test_date_mode_accepts_database_string(mode):
    dates = ["2026-12-01", "2026-12-02"]
    assert expand_candidate_dates(mode.value, TODAY, dates) == expand_candidate_dates(
        mode, TODAY, dates
    )


def test_unknown_mode_and_datetime_rejected():
    with pytest.raises(InvalidDateSelectionError):
        expand_candidate_dates("unknown", TODAY)
    with pytest.raises(InvalidDateSelectionError):
        expand_candidate_dates(DateMode.CUSTOM_DATES, TODAY, [datetime(2026, 12, 1)])


def test_coefficient_limit_inclusive_and_negative_rejected():
    assert is_coefficient_ok(0, 0)
    assert is_coefficient_ok(5, 5)
    assert not is_coefficient_ok(6, 5)
    assert not is_coefficient_ok(-1, 5)


def test_match_slots_filters_and_sorts():
    d4, d5, d6 = (TODAY + timedelta(days=i) for i in (4, 5, 6))
    slots = [
        _slot(d6, 0),
        _slot(d5, 3),
        _slot(d4, 3),
        _slot(d4, 7),  # выше лимита
        _slot(TODAY + timedelta(days=2), 0),  # запрещено защитой
        _slot(d4, 0, wh="other"),
        _slot(d4, 0, st="monopallet"),
        _slot(d5, -1),  # приёмка закрыта
    ]
    criteria = SlotCriteria("kazan", "box", DateMode.WEEK, max_coefficient=5)
    result = match_slots(slots, criteria, TODAY)
    assert [(s.slot_date, s.coefficient) for s in result] == [(d6, 0), (d4, 3), (d5, 3)]
    assert select_best_slot(slots, criteria, TODAY) == result[0]


def test_match_slots_protection_off_allows_today():
    slots = [_slot(TODAY, 1)]
    on = SlotCriteria("kazan", "box", DateMode.WEEK, 5, protection_72h=True)
    off = SlotCriteria("kazan", "box", DateMode.WEEK, 5, protection_72h=False)
    assert select_best_slot(slots, on, TODAY) is None
    assert select_best_slot(slots, off, TODAY) == slots[0]


def test_match_slots_invalid_max_coefficient():
    with pytest.raises(InvalidDateSelectionError):
        match_slots([], SlotCriteria("kazan", "box", DateMode.WEEK, 21), TODAY)
    with pytest.raises(InvalidDateSelectionError):
        match_slots([], SlotCriteria("kazan", "box", DateMode.WEEK, -1), TODAY)


def test_status_machine_transitions():
    for target in (
        RequestStatus.COMPLETED,
        RequestStatus.CANCELLED,
        RequestStatus.EXPIRED,
        RequestStatus.ERROR,
    ):
        assert can_transition(RequestStatus.ACTIVE, target)
        assert transition_status(RequestStatus.ACTIVE, target) == target
        assert is_terminal(target)
        for other in RequestStatus:
            assert not can_transition(target, other)
            with pytest.raises(InvalidStatusTransitionError):
                transition_status(target, other)

    assert not is_terminal(RequestStatus.ACTIVE)
    assert not can_transition(RequestStatus.ACTIVE, RequestStatus.ACTIVE)
