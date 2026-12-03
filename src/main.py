import asyncio
import logging
from pathlib import Path
import sys

import asyncpg
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bot.handlers import router
from config import Settings
from domain.token_security import TokenCipher
from domain.wb_token_service import WBTokenService
from integrations.wb_api_client import WBApiClient
from storage.request_repository import RequestRepository

ROOT = Path(__file__).resolve().parent.parent


async def _apply_migrations(pool: asyncpg.Pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        for migration in sorted((ROOT / "migrations").glob("*.sql")):
            async with conn.transaction():
                applied = await conn.fetchval(
                    "SELECT 1 FROM schema_migrations WHERE filename = $1",
                    migration.name,
                )
                if applied:
                    continue
                await conn.execute(migration.read_text(encoding="utf-8"))
                await conn.execute(
                    "INSERT INTO schema_migrations (filename) VALUES ($1)",
                    migration.name,
                )


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    bot: Bot | None = None
    try:
        bot = Bot(token=settings.telegram_bot_token)
        dispatcher = Dispatcher(storage=MemoryStorage())
        dispatcher.include_router(router)
        repository = RequestRepository(pool)
        dispatcher["repo"] = repository
        dispatcher["wb_token_service"] = WBTokenService(
            repository,
            TokenCipher(settings.wb_token_encryption_key),
            WBApiClient(),
        )
        await _apply_migrations(pool)
        await dispatcher.start_polling(bot)
    finally:
        if bot is not None:
            await bot.session.close()
        await pool.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (ValueError, asyncpg.PostgresError) as exc:
        logging.basicConfig(level=logging.ERROR)
        logging.getLogger(__name__).error("Bot startup failed: %s", exc)
        raise SystemExit(1) from exc