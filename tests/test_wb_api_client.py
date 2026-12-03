from unittest.mock import AsyncMock, Mock, patch

import pytest

from integrations.wb_api_client import SUPPLIES_PING_URL, WBApiClient, looks_like_wb_jwt


@pytest.mark.parametrize("token", ["a.b.c", "header.payload.signature"])
def test_jwt_shape_is_accepted(token):
    assert looks_like_wb_jwt(token)


@pytest.mark.parametrize("token", ["", "one-part", "a..c", ".b.c", "a.b.", "a.b.c" * 3000])
def test_invalid_jwt_shape_is_rejected(token):
    assert not looks_like_wb_jwt(token)


@pytest.mark.asyncio
async def test_ping_sends_authorization_header_without_redirects():
    response = Mock(status=200)
    response.__aenter__ = AsyncMock(return_value=response)
    response.__aexit__ = AsyncMock(return_value=None)
    session = Mock()
    session.get = Mock(return_value=response)
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)

    with patch("integrations.wb_api_client.aiohttp.ClientSession", return_value=session):
        result = await WBApiClient().check_supplies_token("a.b.c")

    assert result.valid
    session.get.assert_called_once_with(
        SUPPLIES_PING_URL,
        headers={"Authorization": "a.b.c"},
        allow_redirects=False,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("status,reason", [(401, "unauthorized"), (403, "forbidden"), (429, "rate_limited")])
async def test_ping_classifies_non_success_status(status, reason):
    response = Mock(status=status)
    response.__aenter__ = AsyncMock(return_value=response)
    response.__aexit__ = AsyncMock(return_value=None)
    session = Mock(get=Mock(return_value=response))
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)

    with patch("integrations.wb_api_client.aiohttp.ClientSession", return_value=session):
        result = await WBApiClient().check_supplies_token("a.b.c")
    assert not result.valid
    assert result.reason == reason


@pytest.mark.asyncio
async def test_malformed_token_does_not_make_network_request():
    client = WBApiClient()
    with patch("integrations.wb_api_client.aiohttp.ClientSession") as session:
        result = await client.check_supplies_token("not-a-jwt")
    assert result.reason == "invalid_format"
    session.assert_not_called()