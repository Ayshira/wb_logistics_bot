from datetime import date

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove

from domain.slot_matcher import DateMode, InvalidDateSelectionError, allowed_dates
from storage.request_repository import RequestRepository

router = Router()

MODE_OPTIONS = {"Только поиск": "search", "Автобронирование": "autobook"}
SUPPLY_OPTIONS = {"Короб": "box", "Монопаллета": "monopallet", "Суперсейф": "supersafe"}
DATE_OPTIONS = {
    "Неделя": "week",
    "Месяц": "month",
    "Период дат": "custom_period",
    "Конкретные даты": "custom_dates",
}
YES_NO_OPTIONS = {"Да": True, "Нет": False}


class RequestForm(StatesGroup):
    mode = State()
    warehouse = State()
    supply = State()
    date_mode = State()
    target_dates = State()
    coefficient = State()
    protection = State()


def _keyboard(options: list[str]) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=value) for value in options]],
        resize_keyboard=True,
        one_time_keyboard=True,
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
        "Бот для поиска таймслотов и автобронирования поставок WB.\n\n"
        "Реальная интеграция с Wildberries пока не подключена. Заявки будут сохранены "
        "в статусе «Ожидает интеграции» и не будут выполняться.\n\n"
        "Команды: /new — создать заявку, /requests — мои заявки, "
        "/cancel ID — отменить, /cancel или /stop — остановить создание."
    )


@router.message(Command("new"))
async def new_request(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(RequestForm.mode)
    await message.answer(
        "Выберите режим для этой заявки:",
        reply_markup=_keyboard(list(MODE_OPTIONS)),
    )


@router.message(Command("stop"))
async def stop_request_form(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Создание заявки остановлено.", reply_markup=ReplyKeyboardRemove())


@router.message(RequestForm.mode, F.text & ~F.text.startswith("/"))
async def choose_mode(message: Message, state: FSMContext) -> None:
    mode = MODE_OPTIONS.get((message.text or "").strip())
    if mode is None:
        await message.answer("Выберите один из предложенных режимов.")
        return
    await state.update_data(booking_mode=mode)
    await state.set_state(RequestForm.warehouse)
    await message.answer("Введите название или идентификатор склада WB:", reply_markup=ReplyKeyboardRemove())


@router.message(RequestForm.warehouse, F.text & ~F.text.startswith("/"))
async def enter_warehouse(message: Message, state: FSMContext) -> None:
    warehouse = (message.text or "").strip()
    if not warehouse or len(warehouse) > 100:
        await message.answer("Название склада должно содержать от 1 до 100 символов.")
        return
    await state.update_data(warehouse_id=warehouse)
    await state.set_state(RequestForm.supply)
    await message.answer("Выберите тип поставки:", reply_markup=_keyboard(list(SUPPLY_OPTIONS)))


@router.message(RequestForm.supply, F.text & ~F.text.startswith("/"))
async def choose_supply(message: Message, state: FSMContext) -> None:
    supply = SUPPLY_OPTIONS.get((message.text or "").strip())
    if supply is None:
        await message.answer("Выберите тип поставки с клавиатуры.")
        return
    await state.update_data(supply_type=supply)
    await state.set_state(RequestForm.date_mode)
    await message.answer("Выберите период поиска:", reply_markup=_keyboard(list(DATE_OPTIONS)))


@router.message(RequestForm.date_mode, F.text & ~F.text.startswith("/"))
async def choose_date_mode(message: Message, state: FSMContext) -> None:
    mode = DATE_OPTIONS.get((message.text or "").strip())
    if mode is None:
        await message.answer("Выберите период с клавиатуры.")
        return
    await state.update_data(date_mode=mode)
    if mode in {"custom_dates", "custom_period"}:
        await state.set_state(RequestForm.target_dates)
        prompt = (
            "Введите начало и конец периода через запятую (ГГГГ-ММ-ДД, ГГГГ-ММ-ДД):"
            if mode == "custom_period"
            else "Введите даты через запятую в формате ГГГГ-ММ-ДД:"
        )
        await message.answer(prompt, reply_markup=ReplyKeyboardRemove())
        return
    await state.update_data(target_dates=[])
    await _ask_coefficient(message, state)


@router.message(RequestForm.target_dates, F.text & ~F.text.startswith("/"))
async def enter_target_dates(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    try:
        target_dates = _parse_target_dates(message.text or "", data["date_mode"])
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await state.update_data(target_dates=target_dates)
    await _ask_coefficient(message, state)


async def _ask_coefficient(message: Message, state: FSMContext) -> None:
    await state.set_state(RequestForm.coefficient)
    await message.answer("Введите максимальный коэффициент (целое число от 0 до 20):")


@router.message(RequestForm.coefficient, F.text & ~F.text.startswith("/"))
async def enter_coefficient(message: Message, state: FSMContext) -> None:
    try:
        coefficient = int((message.text or "").strip())
    except ValueError:
        await message.answer("Введите целое число от 0 до 20.")
        return
    if not 0 <= coefficient <= 20:
        await message.answer("Коэффициент должен быть от 0 до 20.")
        return
    await state.update_data(max_coefficient=coefficient)
    await state.set_state(RequestForm.protection)
    await message.answer(
        "Включить защиту +72 часа?",
        reply_markup=_keyboard(list(YES_NO_OPTIONS)),
    )


@router.message(RequestForm.protection, F.text & ~F.text.startswith("/"))
async def finish_request(message: Message, state: FSMContext, repo: RequestRepository) -> None:
    protection = YES_NO_OPTIONS.get((message.text or "").strip())
    if protection is None:
        await message.answer("Выберите «Да» или «Нет».")
        return
    data = await state.get_data()
    user = message.from_user
    if user is None:
        await message.answer("Не удалось определить Telegram-пользователя.")
        await state.clear()
        return
    if not _has_allowed_dates(
        data["date_mode"],
        data["target_dates"],
        protection,
    ):
        await message.answer(
            "В выбранном диапазоне нет доступных дат с учётом защиты +72 часа. "
            "Измените даты или выключите защиту."
        )
        return
    request = await repo.create_request(
        telegram_id=user.id,
        username=user.username,
        booking_mode=data["booking_mode"],
        warehouse_id=data["warehouse_id"],
        supply_type=data["supply_type"],
        date_mode=data["date_mode"],
        target_dates=data["target_dates"],
        max_coefficient=data["max_coefficient"],
        protection_72h=protection,
    )
    await state.clear()
    mode_name = "автобронирование" if data["booking_mode"] == "autobook" else "поиск слотов"
    await message.answer(
        f"Заявка №{request['id']} сохранена ({mode_name}).\n"
        "Статус: ожидает интеграции с WB. Поиск и бронирование пока не выполняются.",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(Command("requests"))
async def list_requests(message: Message, repo: RequestRepository) -> None:
    if message.from_user is None:
        return
    requests = await repo.list_requests(message.from_user.id)
    if not requests:
        await message.answer("У вас пока нет заявок. Создать: /new")
        return
    lines = ["Ваши заявки:"]
    for item in requests:
        mode = "автобронь" if item["booking_mode"] == "autobook" else "поиск"
        lines.append(f"№{item['id']} · {mode} · {item['warehouse_id']} · статус: {item['status']}")
    await message.answer("\n".join(lines))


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