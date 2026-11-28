from datetime import date

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from domain.slot_matcher import DateMode, InvalidDateSelectionError, allowed_dates
from storage.request_repository import RequestRepository

router = Router()

MAIN_MENU = ["➕ Создать автобронь", "📋 Мои заявки", "🔐 Безопасность и помощь"]
SUPPLY_OPTIONS = {"Короб": "box", "Монопаллета": "monopallet", "Суперсейф": "supersafe"}
DATE_OPTIONS = {
    "Неделя": "week",
    "Месяц": "month",
    "Период дат": "custom_period",
    "Конкретные даты": "custom_dates",
}


def _main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=label)] for label in MAIN_MENU],
        resize_keyboard=True,
    )


def _parse_target_dates(text: str, date_mode: str) -> list[str]:
    values = [part.strip() for part in text.replace(";", ",").split(",") if part.strip()]
    expected = 2 if date_mode == "custom_period" else None
    if expected and len(values) != expected:
        raise ValueError("Для периода укажите ровно две даты: ГГГГ-ММ-ДД, ГГГГ-ММ-ДД.")
    if not values:
        raise ValueError("Нужно указать хотя бы одну дату в формате ГГГГ-ММ-ДД.")
    try:
        parsed = [date.fromisoformat(value) for value in values]
    except ValueError as exc:
        raise ValueError("Дата должна быть в формате ГГГГ-ММ-ДД.") from exc
    if date_mode == "custom_period" and parsed[1] < parsed[0]:
        raise ValueError("Дата окончания периода не может быть раньше даты начала.")
    if date_mode == "custom_period":
        return [value.isoformat() for value in parsed]
    return [value.isoformat() for value in sorted(set(parsed))]


def _has_allowed_dates(
    date_mode: str,
    target_dates: list[str],
    protection_72h: bool,
    today: date | None = None,
) -> bool:
    try:
        return bool(
            allowed_dates(
                DateMode(date_mode),
                today or date.today(),
                protection_72h,
                target_dates,
            )
        )
    except (ValueError, InvalidDateSelectionError):
        return False


@router.message(CommandStart())
async def start(message: Message) -> None:
    await message.answer(
        "Здравствуйте! Этот бот предназначен для автобронирования поставки Wildberries "
        "по заданным вами ограничениям.\n\n"
        "Сейчас подключение к API WB ещё не настроено. Бот не получает данные кабинета, "
        "не создаёт брони и не просит пароль от Wildberries. Поэтому создание новых "
        "заявок временно недоступно.\n\n"
        "Когда интеграция будет готова, вы сможете выбрать склад из официального списка WB, "
        "задать даты и лимит коэффициента, проверить сводку и отдельно разрешить автобронь.\n\n"
        "Используйте кнопки меню или команды /new, /requests, /delete ID, /help и /stop.",
        reply_markup=_main_menu(),
    )


@router.message(Command("help"))
async def help_info(message: Message) -> None:
    await message.answer(
        "Безопасность и работа сервиса\n\n"
        "• Бот никогда не запрашивает пароль от аккаунта Wildberries.\n"
        "• Подключение будет выполняться через официальный механизм WB либо API-токен "
        "с минимально необходимыми правами — после проверки документации.\n"
        "• Сейчас бот не принимает и не хранит API-токены WB. До включения подключения "
        "нужно реализовать шифрование, маскировку токена и его удаление при отключении.\n"
        "• Перед созданием заявки будут показаны её параметры, а разрешение на автобронь "
        "запрашивается отдельным действием.\n"
        "• Сейчас интеграция WB не подключена, заявка не создаётся и бронирование не выполняется.",
        reply_markup=_main_menu(),
    )


@router.message(Command("new"))
async def new_request(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "Настройка автобронирования пока недоступна: нет подключённого API Wildberries "
        "и подтверждённого списка складов приёмки.\n\n"
        "Мы не будем просить вас вводить название склада вручную — это может привести "
        "к ошибке при бронировании. Когда каталог WB будет подключён, вы выберете склад "
        "из официального списка по названию, а бот сохранит его ID WB.\n\n"
        "Это ограничение защищает от ошибочного назначения приёмки. Ваши ранее "
        "созданные заявки можно посмотреть через /requests.",
        reply_markup=_main_menu(),
    )


@router.message(F.text == "➕ Создать автобронь")
async def new_request_from_menu(message: Message, state: FSMContext) -> None:
    await new_request(message, state)


@router.message(F.text == "🔐 Безопасность и помощь")
async def help_from_menu(message: Message) -> None:
    await help_info(message)


@router.message(F.text == "📋 Мои заявки")
async def list_requests_from_menu(message: Message, repo: RequestRepository) -> None:
    await list_requests(message, repo)


@router.message(Command("stop"))
async def stop_request_form(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Создание заявки остановлено.", reply_markup=ReplyKeyboardRemove())


@router.message(Command("requests"))
async def list_requests(message: Message, repo: RequestRepository) -> None:
    if message.from_user is None:
        return
    requests = await repo.list_requests(message.from_user.id)
    if not requests:
        await message.answer(
            "У вас пока нет сохранённых заявок. Создать: /new",
            reply_markup=_main_menu(),
        )
        return
    lines = ["Ваши заявки:"]
    for item in requests:
        warehouse = item["warehouse_name"] or "склад не указан"
        mode = "архивный поиск" if item["booking_mode"] == "search" else "автобронь"
        lines.append(f"№{item['id']} · {mode} · {warehouse} · статус: {item['status']}")
    lines.append("Удалить неактивную заявку: /delete ID (бот попросит подтверждение).")
    await message.answer("\n".join(lines), reply_markup=_main_menu())


@router.message(Command("delete"))
async def ask_delete_request(message: Message, repo: RequestRepository) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Укажите номер заявки: /delete ID")
        return
    if message.from_user is None:
        return

    request_id = int(parts[1])
    request = await repo.get_deletable_request(message.from_user.id, request_id)
    if request is None:
        await message.answer(
            "Неактивная заявка с таким номером не найдена. "
            "Если заявка активна, сначала отмените её командой /cancel ID."
        )
        return

    warehouse = request["warehouse_name"] or "склад не указан"
    await message.answer(
        f"Удалить заявку №{request_id}?\n"
        f"Склад: {warehouse}\n"
        f"Статус: {request['status']}\n\n"
        "Удаление необратимо: запись исчезнет из списка и базы. Продолжить?",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Удалить окончательно",
                        callback_data=f"request-delete:confirm:{request_id}",
                    ),
                    InlineKeyboardButton(
                        text="Оставить",
                        callback_data=f"request-delete:cancel:{request_id}",
                    ),
                ]
            ]
        ),
    )


@router.callback_query(F.data.startswith("request-delete:"))
async def handle_delete_confirmation(
    callback: CallbackQuery,
    repo: RequestRepository,
) -> None:
    if not callback.data or callback.from_user is None:
        await callback.answer("Не удалось проверить запрос.", show_alert=True)
        return

    _, action, request_id_text = callback.data.split(":", maxsplit=2)
    if not request_id_text.isdigit():
        await callback.answer("Некорректный номер заявки.", show_alert=True)
        return
    request_id = int(request_id_text)

    if action == "cancel":
        if callback.message and hasattr(callback.message, "edit_text"):
            await callback.message.edit_text("Удаление отменено. Заявка сохранена.")
        await callback.answer("Заявка оставлена")
        return

    if action != "confirm":
        await callback.answer("Неизвестное действие.", show_alert=True)
        return

    deleted = await repo.delete_request(callback.from_user.id, request_id)
    if callback.message and hasattr(callback.message, "edit_text"):
        await callback.message.edit_text(
            f"Заявка №{request_id} удалена окончательно."
            if deleted
            else "Заявка не удалена: она уже активна, удалена или вам не принадлежит."
        )
    await callback.answer("Удалена" if deleted else "Удаление не выполнено")


@router.message(Command("cancel"))
async def cancel_request(
    message: Message,
    repo: RequestRepository,
    state: FSMContext,
) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 1:
        await state.clear()
        await message.answer("Создание заявки остановлено.", reply_markup=ReplyKeyboardRemove())
        return
    if not parts[1].isdigit():
        await message.answer("Укажите номер заявки: /cancel ID")
        return
    if message.from_user is None:
        return
    cancelled = await repo.cancel_request(message.from_user.id, int(parts[1]))
    await message.answer("Заявка отменена." if cancelled else "Активная заявка с таким номером не найдена.")