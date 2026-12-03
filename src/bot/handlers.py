from datetime import date
import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.exceptions import TelegramAPIError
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
from domain.wb_token_service import WBTokenService
from storage.request_repository import RequestRepository

router = Router()
logger = logging.getLogger(__name__)

MAIN_MENU = [
    "🔑 Подключить WB API",
    "➕ Создать автобронь",
    "📋 Мои заявки",
    "🔐 Безопасность и помощь",
]
SUPPLY_OPTIONS = {"Короб": "box", "Монопаллета": "monopallet", "Суперсейф": "supersafe"}
DATE_OPTIONS = {
    "Неделя": "week",
    "Месяц": "month",
    "Период дат": "custom_period",
    "Конкретные даты": "custom_dates",
}


class WBTokenStates(StatesGroup):
    waiting_for_token = State()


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
        "Подключение к WB API доступно по токену: нажмите «🔑 Подключить WB API» или отправьте /connect_wb. "
        "Бот не просит пароль или SMS-код. Сейчас получение данных кабинета возможно только после проверки "
        "токена; бронирование пока не подключено.\n\n"
        "Поиск слотов и бронирование в приложении пока не реализованы.\n\n"
        "Используйте кнопки меню или команды /connect_wb, /wb_status, /disconnect_wb, "
        "/new, /requests, /delete ID и /help.",
        reply_markup=_main_menu(),
    )


@router.message(Command("help"))
async def help_info(message: Message) -> None:
    await message.answer(
        "Безопасность и работа сервиса\n\n"
        "• Бот никогда не запрашивает пароль от аккаунта Wildberries.\n"
        "• Подключение WB выполняется API-токеном с минимально необходимой категорией доступа.\n"
        "• Если вы отправите токен боту, он постарается сразу удалить сообщение. Это не гарантирует "
        "удаление из уведомлений/истории Telegram; для максимальной безопасности токен можно отозвать в кабинете WB.\n"
        "• Токен проверяется для сервиса поставок и хранится в базе только в зашифрованном виде.\n"
        "• Перед созданием заявки будут показаны её параметры, а разрешение на автобронь "
        "запрашивается отдельным действием.\n"
        "• Создание заявок, получение слотов и бронирование пока недоступны; подключение проверяет только /ping сервиса поставок.",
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


@router.message(Command("connect_wb"))
@router.message(F.text == "🔑 Подключить WB API")
async def connect_wb_start(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    if message.chat.type != "private":
        await message.answer("Подключение WB разрешено только в личном чате с ботом.")
        return
    await state.clear()
    await state.set_state(WBTokenStates.waiting_for_token)
    await message.answer(
        "Создайте в кабинете WB API-токен с категорией «Поставки» и минимально нужными правами.\n\n"
        "Отправка токена в Telegram менее безопасна: даже при удалении сообщения копия может остаться "
        "в уведомлениях или истории клиента. Бот попробует удалить ваше сообщение сразу. "
        "Не отправляйте токен в групповой чат.\n\n"
        "Отправьте токен одним сообщением. Для отмены: /cancel_wb."
    )


@router.message(WBTokenStates.waiting_for_token, F.text, ~F.text.startswith("/"))
async def connect_wb_token(
    message: Message,
    state: FSMContext,
    wb_token_service: WBTokenService,
) -> None:
    if message.from_user is None:
        return
    if message.chat.type != "private":
        try:
            await message.delete()
        except TelegramAPIError:
            logger.warning("Could not remove sensitive input sent outside private chat")
        await state.clear()
        await message.answer("Для защиты токена подключение допускается только в личном чате с ботом.")
        return

    # Никогда не проверяем и не сохраняем токен, если не удалось удалить исходное сообщение.
    try:
        await message.delete()
    except TelegramAPIError:
        await state.clear()
        await message.answer(
            "Не удалось удалить сообщение с токеном, поэтому бот не использовал и не сохранил его. "
            "Удалите сообщение вручную и повторите подключение. Если токен успел попасть в уведомления, "
            "отзовите его в кабинете WB."
        )
        return

    token = (message.text or "").strip()
    if not token:
        await state.clear()
        await message.answer("Пустое сообщение удалено. Начните заново: /connect_wb")
        return

    await state.clear()
    try:
        result = await wb_token_service.connect(
            telegram_id=message.from_user.id,
            username=message.from_user.username,
            token=token,
        )
    except Exception as exc:
        # Секрет или исключение провайдера намеренно не пишутся в лог/ответ.
        logger.warning("WB token connection failed (%s)", type(exc).__name__)
        await message.answer("Не удалось выполнить проверку WB API. Попробуйте позже.")
        return
    finally:
        token = ""

    if result.check.valid:
        await message.answer(
            f"WB API подключён для сервиса поставок. Сохранённый токен оканчивается на ••••{result.token_suffix}.\n"
            "Проверка /ping подтверждает только токен и доступ к сервису, но не доступ ко всем методам "
            "поставок и не выполняет бронирование.\n\nОтключить: /disconnect_wb"
        )
        return

    reason = {
        "invalid_format": "Формат токена не похож на JWT.",
        "unauthorized": "WB отклонил токен. Проверьте, что он не отозван и скопирован полностью.",
        "forbidden": "У токена нет разрешения для сервиса поставок.",
        "rate_limited": "WB ограничил частоту запросов. Подождите перед повторной попыткой.",
        "unavailable": "Сервис WB временно недоступен или истёк тайм-аут.",
    }.get(result.check.reason, "WB не подтвердил токен для сервиса поставок.")
    await message.answer(f"Токен не сохранён. {reason}\nСоздать новый токен можно в кабинете WB.")


@router.message(Command("cancel_wb"))
async def cancel_wb_connect(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Подключение WB отменено.", reply_markup=_main_menu())


@router.message(Command("disconnect_wb"))
async def disconnect_wb(message: Message, wb_token_service: WBTokenService) -> None:
    if message.from_user is None or message.chat.type != "private":
        return
    deleted = await wb_token_service.disconnect(message.from_user.id)
    if deleted:
        await message.answer(
            "Локальная копия WB API-токена удалена. Для полного отключения отзовите токен "
            "в кабинете WB; это действие бот выполнить не может.",
            reply_markup=_main_menu(),
        )
    else:
        await message.answer("У вас нет подключённого WB API-токена.", reply_markup=_main_menu())


@router.message(Command("wb_status"))
async def wb_connection_status(message: Message, wb_token_service: WBTokenService) -> None:
    if message.from_user is None or message.chat.type != "private":
        return
    suffix = await wb_token_service.get_token_suffix(message.from_user.id)
    if suffix is None:
        await message.answer("WB API не подключён. Нажмите «🔑 Подключить WB API».")
    else:
        await message.answer(f"Зашифрованный токен сохранён (оканчивается на ••••{suffix}).")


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