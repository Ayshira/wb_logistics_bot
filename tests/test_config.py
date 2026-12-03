import pytest

import config
from config import Settings


def test_settings_load_required_environment_variables(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:telegram-token")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/db")
    monkeypatch.setenv("WB_TOKEN_ENCRYPTION_KEY", "fernet-key-placeholder")

    settings = Settings.from_env()

    assert settings.telegram_bot_token == "123456:telegram-token"
    assert settings.database_url == "postgresql://user:pass@localhost/db"
    assert settings.wb_token_encryption_key == "fernet-key-placeholder"


def test_settings_report_missing_environment_variables(monkeypatch):
    monkeypatch.setattr(config, "ENV_FILE", config.ENV_FILE.with_name("missing-test-env"))
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("WB_TOKEN_ENCRYPTION_KEY", raising=False)

    with pytest.raises(ValueError, match="TELEGRAM_BOT_TOKEN, DATABASE_URL, WB_TOKEN_ENCRYPTION_KEY"):
        Settings.from_env()


def test_settings_load_values_from_env_file(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "TELEGRAM_BOT_TOKEN=123456:from-file\n"
        "DATABASE_URL=postgresql://user:pass@localhost/from_file\n"
        "WB_TOKEN_ENCRYPTION_KEY=fernet-key-from-file\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "ENV_FILE", env_file)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("WB_TOKEN_ENCRYPTION_KEY", raising=False)

    settings = Settings.from_env()

    assert settings.telegram_bot_token == "123456:from-file"
    assert settings.database_url == "postgresql://user:pass@localhost/from_file"
    assert settings.wb_token_encryption_key == "fernet-key-from-file"


def test_environment_variables_override_env_file(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "TELEGRAM_BOT_TOKEN=123456:from-file\n"
        "DATABASE_URL=postgresql://user:pass@localhost/from_file\n"
        "WB_TOKEN_ENCRYPTION_KEY=fernet-key-from-file\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "ENV_FILE", env_file)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:from-environment")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost/from_environment")
    monkeypatch.setenv("WB_TOKEN_ENCRYPTION_KEY", "fernet-key-from-environment")

    settings = Settings.from_env()

    assert settings.telegram_bot_token == "123456:from-environment"
    assert settings.database_url == "postgresql://user:pass@localhost/from_environment"
    assert settings.wb_token_encryption_key == "fernet-key-from-environment"