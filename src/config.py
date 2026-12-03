from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    database_url: str
    wb_token_encryption_key: str

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(ENV_FILE, override=False)
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        database_url = os.getenv("DATABASE_URL", "").strip()
        wb_token_encryption_key = os.getenv("WB_TOKEN_ENCRYPTION_KEY", "").strip()
        missing = [
            name
            for name, value in (
                ("TELEGRAM_BOT_TOKEN", token),
                ("DATABASE_URL", database_url),
                ("WB_TOKEN_ENCRYPTION_KEY", wb_token_encryption_key),
            )
            if not value
        ]
        if missing:
            raise ValueError("Required environment variables are missing: " + ", ".join(missing))
        return cls(
            telegram_bot_token=token,
            database_url=database_url,
            wb_token_encryption_key=wb_token_encryption_key,
        )