from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum

from integrations.wb_client import AcceptanceSlot

MAX_COEFFICIENT_LIMIT = 20
WEEK_DAYS = 7
MONTH_DAYS = 30
# Защита +72ч: запрещены текущие сутки и 3 следующих календарных дня
# (today, today+1, today+2, today+3), первая разрешённая дата — today+4.
PROTECTION_72H_FIRST_ALLOWED_OFFSET_DAYS = 4


class DateMode(str, Enum):
    WEEK = "week"
    MONTH = "month"
    CUSTOM_PERIOD = "custom_period"
    CUSTOM_DATES = "custom_dates"


class RequestStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    ERROR = "error"


class InvalidDateSelectionError(ValueError):
    """Некорректные параметры дат или коэффициента заявки."""


class InvalidStatusTransitionError(Exception):
    """Недопустимый переход статуса заявки."""


# --- State machine заявок -------------------------------------------------

_ALLOWED_TRANSITIONS: dict[RequestStatus, frozenset[RequestStatus]] = {
    RequestStatus.ACTIVE: frozenset(
        {
            RequestStatus.COMPLETED,
            RequestStatus.CANCELLED,
            RequestStatus.EXPIRED,
            RequestStatus.ERROR,
        }
    ),
    RequestStatus.COMPLETED: frozenset(),
    RequestStatus.CANCELLED: frozenset(),
    RequestStatus.EXPIRED: frozenset(),
    RequestStatus.ERROR: frozenset(),
}


def can_transition(current: RequestStatus, target: RequestStatus) -> bool:
    return target in _ALLOWED_TRANSITIONS[current]


def transition_status(current: RequestStatus, target: RequestStatus) -> RequestStatus:
    """Возвращает новый статус или бросает InvalidStatusTransitionError."""
    if not can_transition(current, target):
        raise InvalidStatusTransitionError(
            f"Transition {current.value} -> {target.value} is not allowed"
        )
    return target


def is_terminal(status: RequestStatus) -> bool:
    return not _ALLOWED_TRANSITIONS[status]


# --- Подбор дат -----------------------------------------------------------


def earliest_allowed_date(today: date, protection_72h: bool) -> date:
    if protection_72h:
        return today + timedelta(days=PROTECTION_72H_FIRST_ALLOWED_OFFSET_DAYS)
    return today


def _parse_date(value: date | str) -> date:
    if isinstance(value, datetime):
        raise InvalidDateSelectionError("Expected a calendar date, not a datetime")
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise InvalidDateSelectionError(f"Invalid date value: {value!r}") from exc


def _validate_coefficient(max_coefficient: int) -> None:
    if not 0 <= max_coefficient <= MAX_COEFFICIENT_LIMIT:
        raise InvalidDateSelectionError(
            f"max_coefficient must be in 0..{MAX_COEFFICIENT_LIMIT}, got {max_coefficient}"
        )


def expand_candidate_dates(
    date_mode: DateMode | str,
    today: date,
    target_dates: Sequence[date | str] = (),
) -> list[date]:
    """Все даты режима без учёта защиты 72ч (отсортированы, без дублей).

    week — 7 дней начиная с today, month — 30 дней начиная с today,
    custom_period — target_dates=[начало, конец] включительно,
    custom_dates — конкретные даты из target_dates.
    """
    try:
        date_mode = DateMode(date_mode)
    except (ValueError, TypeError) as exc:
        raise InvalidDateSelectionError(f"Unknown date mode: {date_mode!r}") from exc

    if date_mode is DateMode.WEEK:
        return [today + timedelta(days=i) for i in range(WEEK_DAYS)]
    if date_mode is DateMode.MONTH:
        return [today + timedelta(days=i) for i in range(MONTH_DAYS)]

    parsed = [_parse_date(v) for v in target_dates]
    if date_mode is DateMode.CUSTOM_PERIOD:
        if len(parsed) != 2:
            raise InvalidDateSelectionError("custom_period requires exactly [start, end]")
        start, end = parsed
        if end < start:
            raise InvalidDateSelectionError("custom_period end is before start")
        return [start + timedelta(days=i) for i in range((end - start).days + 1)]

    if date_mode is DateMode.CUSTOM_DATES:
        if not parsed:
            raise InvalidDateSelectionError("custom_dates requires at least one date")
        return sorted(set(parsed))

    raise InvalidDateSelectionError(f"Unknown date mode: {date_mode!r}")


def allowed_dates(
    date_mode: DateMode | str,
    today: date,
    protection_72h: bool,
    target_dates: Sequence[date | str] = (),
) -> list[date]:
    """Даты режима, отфильтрованные по защите 72ч и не раньше сегодняшнего дня."""
    first_allowed = earliest_allowed_date(today, protection_72h)
    return [d for d in expand_candidate_dates(date_mode, today, target_dates) if d >= first_allowed]


def split_custom_dates_into_requests(target_dates: Iterable[date | str]) -> list[date]:
    """custom_dates: 1 дата = 1 автобронь. Возвращает уникальные даты по возрастанию."""
    unique = sorted({_parse_date(v) for v in target_dates})
    if not unique:
        raise InvalidDateSelectionError("custom_dates requires at least one date")
    return unique


# --- Подбор слотов --------------------------------------------------------


@dataclass(frozen=True)
class SlotCriteria:
    warehouse_id: str
    supply_type: str
    date_mode: DateMode | str
    max_coefficient: int
    protection_72h: bool = True
    target_dates: tuple[date | str, ...] = ()


def is_coefficient_ok(coefficient: int, max_coefficient: int) -> bool:
    """Коэффициент подходит, если 0 <= coefficient <= max_coefficient (включительно).

    Отрицательные значения (WB отдаёт -1 для закрытой приёмки) не подходят.
    """
    return 0 <= coefficient <= max_coefficient


def match_slots(
    slots: Iterable[AcceptanceSlot],
    criteria: SlotCriteria,
    today: date,
) -> list[AcceptanceSlot]:
    """Подходящие слоты: меньший коэффициент, затем более ранняя дата."""
    _validate_coefficient(criteria.max_coefficient)
    dates = set(
        allowed_dates(criteria.date_mode, today, criteria.protection_72h, criteria.target_dates)
    )
    matched = [
        s
        for s in slots
        if s.warehouse_id == criteria.warehouse_id
        and s.supply_type == criteria.supply_type
        and s.slot_date in dates
        and is_coefficient_ok(s.coefficient, criteria.max_coefficient)
    ]
    return sorted(matched, key=lambda s: (s.coefficient, s.slot_date))


def select_best_slot(
    slots: Iterable[AcceptanceSlot],
    criteria: SlotCriteria,
    today: date,
) -> AcceptanceSlot | None:
    matched = match_slots(slots, criteria, today)
    return matched[0] if matched else None

