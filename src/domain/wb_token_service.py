from dataclasses import dataclass

from domain.token_security import TokenCipher
from integrations.wb_api_client import WBApiClient, WBTokenCheck
from storage.request_repository import RequestRepository


@dataclass(frozen=True)
class TokenConnectResult:
    check: WBTokenCheck
    token_suffix: str | None = None


class WBTokenService:
    def __init__(self, repository: RequestRepository, cipher: TokenCipher, client: WBApiClient):
        self._repository = repository
        self._cipher = cipher
        self._client = client

    async def connect(self, telegram_id: int, username: str | None, token: str) -> TokenConnectResult:
        check = await self._client.check_supplies_token(token)
        if not check.valid:
            return TokenConnectResult(check)
        encrypted = self._cipher.encrypt(token)
        suffix = token[-4:]
        await self._repository.save_wb_api_token(
            telegram_id=telegram_id,
            username=username,
            encrypted_token=encrypted,
            token_suffix=suffix,
        )
        return TokenConnectResult(check, token_suffix=suffix)

    async def disconnect(self, telegram_id: int) -> bool:
        return await self._repository.delete_wb_api_token(telegram_id)

    async def get_token(self, telegram_id: int) -> str | None:
        credential = await self._repository.get_wb_api_credential(telegram_id)
        if credential is None:
            return None
        return self._cipher.decrypt(credential["encrypted_token"])

    async def get_token_suffix(self, telegram_id: int) -> str | None:
        credential = await self._repository.get_wb_api_credential(telegram_id)
        if credential is None:
            return None
        return credential["token_suffix"]