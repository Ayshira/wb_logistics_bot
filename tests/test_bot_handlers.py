from datetime import date
from types import SimpleNamespace

import pytest

from bot.handlers import finish_request, stop_request_form


class _FakeState:
    def __init__(self, data: dict):
        self.data = data
        self.cleared = False
        self.current_state = None

    async def get_data(self):
        return self.data

    async def clear(self):
        self.data = {}
        self.cleared = True


class _FakeMessage:
    def __init__(self, text: str, user_id: int = 123):
        self.text = text
        self.from_user = SimpleNamespace(id=user_id, username="seller")
        self.answers: list[str] = []

    async def answer(self, text: str, **kwargs):
        self.answers.append(text)


class _FakeRepository:
    def __init__(self):
        self.create_args = None

    async def create_request(self, **kwargs):
        self.create_args = kwargs
        return {"id": 55}


class _FixedDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 11, 26)


@pytest.mark.asyncio
async def test_finish_request_saves_user_selected_mode_and_warns_about_pending_integration():
    state = _FakeState(
        {
            "booking_mode": "autobook",
            "warehouse_id": "Казань",
            "supply_type": "box",
            "date_mode": "week",
            "target_dates": [],
            "max_coefficient": 5,
        }
    )
    message = _FakeMessage("Да")
    repo = _FakeRepository()

    await finish_request(message, state, repo)

    assert repo.create_args["booking_mode"] == "autobook"
    assert repo.create_args["telegram_id"] == 123
    assert repo.create_args["protection_72h"] is True
    assert state.cleared
    assert "№55" in message.answers[0]
    assert "ожидает интеграции" in message.answers[0]
    assert "не выполняются" in message.answers[0]


@pytest.mark.asyncio
async def test_finish_request_does_not_save_dates_excluded_by_72_hour_protection(monkeypatch):
    import bot.handlers as handlers

    monkeypatch.setattr(handlers, "date", _FixedDate)
    state = _FakeState(
        {
            "booking_mode": "search",
            "warehouse_id": "Казань",
            "supply_type": "box",
            "date_mode": "custom_dates",
            "target_dates": ["2026-11-29"],
            "max_coefficient": 5,
        }
    )
    message = _FakeMessage("Да")
    repo = _FakeRepository()

    await finish_request(message, state, repo)

    assert repo.create_args is None
    assert not state.cleared
    assert "нет доступных дат" in message.answers[0]


@pytest.mark.asyncio
async def test_stop_command_clears_form_state():
    state = _FakeState({"booking_mode": "search"})
    message = _FakeMessage("/stop")

    await stop_request_form(message, state)

    assert state.cleared
    assert message.answers == ["Создание заявки остановлено."]