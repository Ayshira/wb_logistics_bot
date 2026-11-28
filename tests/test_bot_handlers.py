from types import SimpleNamespace

import pytest

from bot.handlers import help_info, new_request, start


class _FakeState:
    def __init__(self):
        self.cleared = False

    async def clear(self):
        self.cleared = True


class _FakeMessage:
    def __init__(self):
        self.from_user = SimpleNamespace(id=123, username="seller")
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))


@pytest.mark.asyncio
async def test_start_explains_service_limits_and_shows_main_menu():
    message = _FakeMessage()

    await start(message)

    text, options = message.answers[0]
    assert "не просит пароль" in text
    assert "создание новых заявок временно недоступно" in text
    assert options["reply_markup"] is not None


@pytest.mark.asyncio
async def test_new_request_blocks_free_text_warehouse_until_wb_catalog_exists():
    message = _FakeMessage()
    state = _FakeState()

    await new_request(message, state)

    text, _ = message.answers[0]
    assert state.cleared
    assert "не будем просить вас вводить название склада вручную" in text
    assert "официального списка по названию" in text


@pytest.mark.asyncio
async def test_help_describes_token_safety_without_claiming_absolute_guarantee():
    message = _FakeMessage()

    await help_info(message)

    text, _ = message.answers[0]
    assert "никогда не запрашивает пароль" in text
    assert "не принимает и не хранит API-токены" in text
    assert "нужно реализовать шифрование" in text
    assert "не подключена" in text