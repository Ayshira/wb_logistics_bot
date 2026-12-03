from unittest.mock import AsyncMock, Mock

import pytest
from playwright.async_api import Error, TimeoutError as PlaywrightTimeoutError

from src.wb_browser_check import check_page, inspect_profile, visible_label


@pytest.mark.asyncio
@pytest.mark.parametrize("success", [True, False])
async def test_check_page_opens_and_closes_context(tmp_path, success):
    page = Mock()
    page.goto = AsyncMock(return_value=Mock(ok=success))
    page.wait_for_event = AsyncMock()
    context = Mock(pages=[page], close=AsyncMock())
    chromium = Mock(launch_persistent_context=AsyncMock(return_value=context))
    profile = tmp_path / "profile"
    edge = tmp_path / "edge.exe"

    assert await check_page(chromium, edge, profile) == (0 if success else 1)
    chromium.launch_persistent_context.assert_awaited_once_with(
        user_data_dir=str(profile), executable_path=str(edge), headless=False
    )
    context.close.assert_awaited_once()
    assert page.wait_for_event.await_count == int(success)


@pytest.mark.asyncio
async def test_check_page_can_open_seller_in_its_own_profile(tmp_path):
    page = Mock(goto=AsyncMock(return_value=Mock(ok=True)), wait_for_event=AsyncMock())
    context = Mock(pages=[page], close=AsyncMock())
    chromium = Mock(launch_persistent_context=AsyncMock(return_value=context))
    profile = tmp_path / "seller-profile"
    edge = tmp_path / "edge.exe"

    assert await check_page(
        chromium, edge, profile, "https://seller.wildberries.ru/", "WB Seller"
    ) == 0
    chromium.launch_persistent_context.assert_awaited_once_with(
        user_data_dir=str(profile), executable_path=str(edge), headless=False
    )
    page.goto.assert_awaited_once_with(
        "https://seller.wildberries.ru/", wait_until="domcontentloaded", timeout=30000
    )
    context.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_visible_label_ignores_hidden_matches():
    locator = Mock()
    locator.count = AsyncMock(return_value=2)
    locator.nth.side_effect = [Mock(is_visible=AsyncMock(return_value=False)),
                               Mock(is_visible=AsyncMock(return_value=True))]
    page = Mock(get_by_text=Mock(return_value=locator))
    assert await visible_label(page, "Профиль") is True
    page.get_by_text.assert_called_once_with("Профиль", exact=True)


@pytest.mark.asyncio
async def test_inspection_reports_only_labels_and_closes(tmp_path, capsys):
    locator = Mock(count=AsyncMock(return_value=0))
    page = Mock(goto=AsyncMock(return_value=Mock(ok=True)),
                wait_for_timeout=AsyncMock(), get_by_text=Mock(return_value=locator))
    context = Mock(pages=[page], close=AsyncMock())
    chromium = Mock(launch_persistent_context=AsyncMock(return_value=context))
    assert await inspect_profile(chromium, tmp_path / "edge", tmp_path / "profile", "Тест")
    output = capsys.readouterr().out
    assert "Профиль=нет, Войти=нет" in output
    assert "Статус входа неизвестен" in output
    context.close.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("result, expected", [
    (Mock(ok=False, status=498), "HTTP: 498"),
    (None, "HTTP: нет ответа"),
    (PlaywrightTimeoutError("secret"), "тип: тайм-аут"),
    (Error("secret"), "тип: ошибка браузера или сети"),
])
async def test_failure_diagnostics_hide_url_and_errors(tmp_path, capsys, result, expected):
    goto = AsyncMock(side_effect=result) if isinstance(result, Exception) else AsyncMock(return_value=result)
    page = Mock(url="https://other.example/path?token=secret", goto=goto)
    context = Mock(pages=[page], close=AsyncMock())
    chromium = Mock(launch_persistent_context=AsyncMock(return_value=context))
    assert not await inspect_profile(chromium, tmp_path / "edge", tmp_path / "profile", "Тест")
    output = capsys.readouterr().out
    assert expected in output
    assert "другой домен: да" in output
    assert "secret" not in output and "other.example" not in output
    context.close.assert_awaited_once()