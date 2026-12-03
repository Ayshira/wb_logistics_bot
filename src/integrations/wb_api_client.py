from dataclasses import dataclass

import aiohttp


SUPPLIES_PING_URL = "https://supplies-api.wildberries.ru/ping"


class WBApiError(Exception):
    """Безопасно классифицированная ошибка WB API, не содержит токен."""


@dataclass(frozen=True)
class WBTokenCheck:
    valid: bool
    reason: str


def looks_like_wb_jwt(token: str) -> bool:
    parts = token.split(".")
    return len(parts) == 3 and all(parts) and len(token) <= 8192


class WBApiClient:
    def __init__(self, timeout_seconds: float = 15):
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)

    async def check_supplies_token(self, token: str) -> WBTokenCheck:
        if not looks_like_wb_jwt(token):
            return WBTokenCheck(False, "invalid_format")
        try:
            async with aiohttp.ClientSession(timeout=self._timeout) as session:
                async with session.get(
                    SUPPLIES_PING_URL,
                    headers={"Authorization": token},
                    allow_redirects=False,
                ) as response:
                    if response.status == 200:
                        return WBTokenCheck(True, "ok")
                    if response.status == 401:
                        return WBTokenCheck(False, "unauthorized")
                    if response.status == 403:
                        return WBTokenCheck(False, "forbidden")
                    if response.status == 429:
                        return WBTokenCheck(False, "rate_limited")
                    return WBTokenCheck(False, "wb_error")
        except (aiohttp.ClientError, TimeoutError):
            return WBTokenCheck(False, "unavailable")