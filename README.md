# WB Logistics Bot MVP

Telegram-бот готовится к автобронированию поставок Wildberries. Поиск без бронирования исключён из MVP. Реальный клиент Wildberries пока не подключён, поэтому создание новых заявок заблокировано: бот не принимает свободный текст вместо официального ID склада и не выполняет бронирования.

## Требования

- Python 3.12+
- PostgreSQL 14+
- Telegram Bot API token (получить у BotFather)

## Простой локальный запуск (Windows)

Скопируйте `.env.example` в `.env`, укажите в `.env` свой токен Telegram и пароль базы. Настоящий `.env` исключён из Git.

```text
TELEGRAM_BOT_TOKEN=токен_от_BotFather
DATABASE_URL=postgresql://postgres:пароль@localhost:5432/wb_logistic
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
- `/new` — начать настройку автоброни. Пока API WB и официальный список складов не подключены, сохранение новых заявок отключено.
- `/requests` — показать последние заявки пользователя.
- `/cancel ID` — отменить свою ожидающую или активную заявку.
- `/cancel` или `/stop` — остановить текущий диалог создания заявки.

Планируемый интерфейс покажет пользователю параметры и отдельно запросит согласие на автоматическое бронирование в заданных пределах. До подключения проверенного API WB форма не создаёт исполняемые заявки.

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
