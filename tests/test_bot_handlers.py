from types import SimpleNamespace

import pytest

from bot.handlers import (
    ask_delete_request,
    handle_delete_confirmation,
    help_info,
    new_request,
    start,
)


class _FakeState:
    def __init__(self):
        self.cleared = False

    async def clear(self):
        self.cleared = True


class _FakeMessage:
    def __init__(self, text="/start", user_id=123):
        self.text = text
        self.from_user = SimpleNamespace(id=user_id, username="seller")
        self.answers = []
        self.edits = []

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))

    async def edit_text(self, text, **kwargs):
        self.edits.append(text)


class _FakeRequestRepository:
    def __init__(self, request=None, delete_result=True):
        self.request = request
        self.delete_result = delete_result
        self.delete_args = None

    async def get_deletable_request(self, telegram_id, request_id):
        self.lookup_args = (telegram_id, request_id)
        return self.request

    async def delete_request(self, telegram_id, request_id):
        self.delete_args = (telegram_id, request_id)
        return self.delete_result


class _FakeCallback:
    def __init__(self, data, user_id=123):
        self.data = data
        self.from_user = SimpleNamespace(id=user_id)
        self.message = _FakeMessage()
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


@pytest.mark.asyncio
async def test_delete_command_shows_request_details_and_confirmation_buttons():
    message = _FakeMessage("/delete 42")
    repo = _FakeRequestRepository(
        request={"id": 42, "status": "cancelled", "warehouse_name": "Казань"}
    )

    await ask_delete_request(message, repo)

    assert repo.lookup_args == (123, 42)
    text, options = message.answers[0]
    assert "удаление необратимо" in text.lower()
    keyboard = options["reply_markup"].inline_keyboard
    assert keyboard[0][0].callback_data == "request-delete:confirm:42"
    assert keyboard[0][1].callback_data == "request-delete:cancel:42"


@pytest.mark.asyncio
async def test_confirm_delete_deletes_only_for_callback_owner():
    callback = _FakeCallback("request-delete:confirm:42", user_id=777)
    repo = _FakeRequestRepository(delete_result=True)

    await handle_delete_confirmation(callback, repo)

    assert repo.delete_args == (777, 42)
    assert callback.message.edits == ["Заявка №42 удалена окончательно."]
    assert callback.answers == [("Удалена", {})]


@pytest.mark.asyncio
async def test_cancel_delete_keeps_request_without_calling_repository_delete():
    callback = _FakeCallback("request-delete:cancel:42")
    repo = _FakeRequestRepository()

    await handle_delete_confirmation(callback, repo)

    assert repo.delete_args is None
    assert callback.message.edits == ["Удаление отменено. Заявка сохранена."]