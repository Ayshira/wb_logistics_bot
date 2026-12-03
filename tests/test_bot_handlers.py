from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram.exceptions import TelegramAPIError

from bot.handlers import (
    ask_delete_request,
    connect_wb_start,
    connect_wb_token,
    disconnect_wb,
    handle_delete_confirmation,
    help_info,
    new_request,
    start,
    wb_connection_status,
)


class _FakeState:
    def __init__(self):
        self.cleared = False

    async def clear(self):
        self.cleared = True


class _FakeMessage:
    def __init__(self, text="/start", user_id=123, chat_type="private", delete_error=None):
        self.text = text
        self.from_user = SimpleNamespace(id=user_id, username="seller")
        self.chat = SimpleNamespace(type=chat_type)
        self.delete_error = delete_error
        self.deleted = False
        self.answers = []
        self.edits = []

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))

    async def delete(self):
        if self.delete_error:
            raise self.delete_error
        self.deleted = True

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


class _FakeTokenService:
    def __init__(self, check=None, disconnect_result=True):
        self.check = check or SimpleNamespace(valid=True, reason="ok")
        self.disconnect_result = disconnect_result
        self.connect_args = None
        self.disconnected_user = None

    async def connect(self, **kwargs):
        self.connect_args = kwargs
        return SimpleNamespace(check=self.check, token_suffix="1234")

    async def disconnect(self, telegram_id):
        self.disconnected_user = telegram_id
        return self.disconnect_result

    async def get_token_suffix(self, telegram_id):
        self.status_user = telegram_id
        return "1234"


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
    assert "бронирование пока не подключено" in text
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
    assert "постарается сразу удалить сообщение" in text
    assert "зашифрованном виде" in text
    assert "пока недоступны" in text


@pytest.mark.asyncio
async def test_connect_wb_warns_about_telegram_and_sets_state():
    message = _FakeMessage()
    state = _FakeState()
    state.set_state = AsyncMock()

    await connect_wb_start(message, state)

    assert state.cleared
    state.set_state.assert_awaited_once()
    assert "менее безопасна" in message.answers[0][0]


@pytest.mark.asyncio
async def test_token_message_is_deleted_before_validation_and_saved():
    message = _FakeMessage("aaa.bbb.ccc")
    service = _FakeTokenService()
    state = _FakeState()
    events = []
    original_delete = message.delete

    async def delete_first():
        await original_delete()
        events.append("deleted")

    async def connect(**kwargs):
        events.append("validated")
        service.connect_args = kwargs
        return SimpleNamespace(check=SimpleNamespace(valid=True), token_suffix="cccc")

    message.delete = delete_first
    service.connect = connect
    await connect_wb_token(message, state, service)

    assert events == ["deleted", "validated"]
    assert service.connect_args["token"] == "aaa.bbb.ccc"
    assert message.deleted and state.cleared
    assert "••••cccc" in message.answers[0][0]
    assert "aaa.bbb.ccc" not in message.answers[0][0]


@pytest.mark.asyncio
async def test_token_is_not_used_when_message_delete_fails():
    message = _FakeMessage(
        "aaa.bbb.ccc",
        delete_error=TelegramAPIError(method=Mock(), message="delete denied"),
    )
    service = _FakeTokenService()
    state = _FakeState()

    await connect_wb_token(message, state, service)

    assert service.connect_args is None
    assert state.cleared
    assert "не использовал и не сохранил" in message.answers[0][0]


@pytest.mark.asyncio
async def test_connect_wb_is_private_chat_only():
    message = _FakeMessage(chat_type="group")
    state = _FakeState()
    state.set_state = AsyncMock()
    await connect_wb_start(message, state)
    assert "только в личном чате" in message.answers[0][0]
    state.set_state.assert_not_awaited()


@pytest.mark.asyncio
async def test_token_sent_to_group_is_deleted_and_never_validated():
    message = _FakeMessage("aaa.bbb.ccc", chat_type="group")
    service = _FakeTokenService()
    state = _FakeState()

    await connect_wb_token(message, state, service)

    assert message.deleted
    assert service.connect_args is None
    assert state.cleared
    assert "только в личном чате" in message.answers[0][0]


@pytest.mark.asyncio
async def test_disconnect_removes_only_telegram_users_credential():
    message = _FakeMessage(user_id=987)
    service = _FakeTokenService()
    await disconnect_wb(message, service)
    assert service.disconnected_user == 987
    assert "отзовите токен" in message.answers[0][0]


@pytest.mark.asyncio
async def test_wb_status_shows_only_masked_suffix():
    message = _FakeMessage(user_id=987)
    service = _FakeTokenService()
    await wb_connection_status(message, service)
    assert service.status_user == 987
    assert message.answers[0][0] == "Зашифрованный токен сохранён (оканчивается на ••••1234)."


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