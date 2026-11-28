# WB Logistics Bot MVP

Telegram-бот для создания заявок на поиск таймслотов Wildberries. Для каждой заявки пользователь выбирает режим: только поиск или автобронирование. Реальный клиент Wildberries пока не подключён, поэтому бот сохраняет заявки со статусом `pending_integration`; поиск и бронирование не выполняются.

## Требования

- Python 3.12+
- PostgreSQL 14+
- Telegram Bot API token (получить у BotFather)

## Простой локальный запуск (Windows)

Скопируйте `.env.example` в `.env`, укажите в `.env` свой токен Telegram и пароль базы. Настоящий `.env` исключён из Git.

```text
TELEGRAM_BOT_TOKEN=токен_от_BotFather
DATABASE_URL=postgresql://postgres:пароль@localhost:5432/wb_logistics
```

Затем в PowerShell из папки проекта выполните:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m src.main
```

Создайте базу данных заранее. При старте бот применяет SQL-миграции один раз, используя таблицу `schema_migrations`, и запускается через long polling.

## Команды бота

- `/start` — описание возможностей и текущих ограничений.
- `/new` — создать заявку: выбрать режим, склад, тип поставки, даты, коэффициент и защиту +72 часа.
- `/requests` — показать последние заявки пользователя.
- `/cancel ID` — отменить свою ожидающую или активную заявку.
- `/cancel` или `/stop` — остановить текущий диалог создания заявки.

«Автобронирование» фиксирует выбор пользователя, но не инициирует бронь до появления проверенной интеграции WB. Поиск пока также не опрашивает WB и не отправляет уведомления.

## Проверки

```powershell
python -m pytest -q
```

Unit-тестам не нужны PostgreSQL или токен Telegram. Для запуска приложения нужны обе переменные окружения и доступный PostgreSQL.

## Структура

- `src/main.py` — запуск long polling, подключение PostgreSQL и миграции.
- `src/bot/handlers.py` — Telegram-сценарии заявок.
- `src/storage/request_repository.py` — хранение заявок и пользователей.
- `src/domain/` — правила подбора слотов и операции баланса.
- `src/integrations/` — контракт WB и тестовый `MockWBClient`.
- `migrations/` — схема БД.
