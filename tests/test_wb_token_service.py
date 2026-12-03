from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from cryptography.fernet import Fernet

from domain.token_security import TokenCipher
from domain.wb_token_service import WBTokenService
from integrations.wb_api_client import WBTokenCheck


@pytest.mark.asyncio
async def test_service_validates_then_encrypts_and_saves_for_user():
    repository = SimpleNamespace(save_wb_api_token=AsyncMock())
    client = SimpleNamespace(check_supplies_token=AsyncMock(return_value=WBTokenCheck(True, "ok")))
    cipher = TokenCipher(Fernet.generate_key().decode("ascii"))
    service = WBTokenService(repository, cipher, client)

    result = await service.connect(telegram_id=100, username="seller", token="a.b.c")

    assert result.check.valid
    assert result.token_suffix == "a.b.c"[-4:]
    client.check_supplies_token.assert_awaited_once_with("a.b.c")
    kwargs = repository.save_wb_api_token.await_args.kwargs
    assert kwargs["telegram_id"] == 100
    assert kwargs["token_suffix"] == "a.b.c"[-4:]
    assert cipher.decrypt(kwargs["encrypted_token"]) == "a.b.c"


@pytest.mark.asyncio
async def test_service_does_not_save_token_when_wb_rejects_it():
    repository = SimpleNamespace(save_wb_api_token=AsyncMock())
    client = SimpleNamespace(
        check_supplies_token=AsyncMock(return_value=WBTokenCheck(False, "unauthorized"))
    )
    service = WBTokenService(repository, TokenCipher(Fernet.generate_key().decode()), client)

    result = await service.connect(telegram_id=100, username=None, token="a.b.c")

    assert not result.check.valid
    repository.save_wb_api_token.assert_not_awaited()