"""Ручная проверка загрузки WB через Playwright в отдельном профиле Edge."""

import asyncio
import sys
import tempfile
from urllib.parse import urlsplit

from playwright.async_api import Error, TimeoutError as PlaywrightTimeoutError, async_playwright

from src.wb_session_experiment import (
    PROFILE,
    SELLER_PROFILE,
    SELLER_URL,
    WB_URL,
    find_edge,
)


async def check_page(chromium, edge_path, profile=PROFILE, url=WB_URL, label="WB"):
    context = await chromium.launch_persistent_context(
        user_data_dir=str(profile), executable_path=str(edge_path), headless=False
    )
    try:
        page = context.pages[0] if context.pages else await context.new_page()
        response = await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        if response is None or not response.ok:
            print(f"Страница {label} не загрузилась успешно. Вход не проверен.", flush=True)
            return 1
        print(f"Страница {label} загрузилась. Проверьте её визуально в окне браузера.", flush=True)
        print("Закройте окно браузера для завершения проверки.", flush=True)
        await page.wait_for_event("close", timeout=0)
        return 0
    finally:
        await context.close()


async def visible_label(page, text):
    """Проверяет только видимость заданной надписи, не выводя содержимое страницы."""
    labels = page.get_by_text(text, exact=True)
    for index in range(await labels.count()):
        if await labels.nth(index).is_visible():
            return True
    return False


def report_load_failure(label, page, response=None, error_kind=None):
    status = str(response.status) if response is not None else "нет ответа"
    try:
        host = urlsplit(page.url).hostname
        expected_host = urlsplit(WB_URL).hostname
        redirected = "нет" if host == expected_host else "да" if host else "неизвестно"
    except ValueError:
        redirected = "неизвестно"
    print(f"{label}: загрузка не удалась; HTTP: {status}; другой домен: {redirected}; "
          f"тип: {error_kind or 'неуспешный ответ'}. Статус входа неизвестен.", flush=True)


async def inspect_profile(chromium, edge_path, profile, label):
    context = await chromium.launch_persistent_context(
        user_data_dir=str(profile), executable_path=str(edge_path), headless=False
    )
    try:
        page = context.pages[0] if context.pages else await context.new_page()
        try:
            response = await page.goto(WB_URL, wait_until="domcontentloaded", timeout=30000)
        except PlaywrightTimeoutError:
            report_load_failure(label, page, error_kind="тайм-аут")
            return False
        except Error:
            report_load_failure(label, page, error_kind="ошибка браузера или сети")
            return False
        if response is None or not response.ok:
            report_load_failure(label, page, response)
            return False
        print(f"{label}: дождитесь загрузки страницы. Через 10 секунд проверим надписи.", flush=True)
        await page.wait_for_timeout(10000)
        profile_visible = await visible_label(page, "Профиль")
        login_visible = await visible_label(page, "Войти")
        print(f"{label}: Профиль={'да' if profile_visible else 'нет'}, "
              f"Войти={'да' if login_visible else 'нет'}. Статус входа неизвестен.", flush=True)
        return True
    finally:
        await context.close()


async def compare_profiles(chromium, edge_path):
    if not PROFILE.is_dir():
        print("Сохранённый экспериментальный профиль не найден; сравнение отменено.")
        return 1
    if not await inspect_profile(chromium, edge_path, PROFILE, "Сохранённый профиль"):
        return 1
    with tempfile.TemporaryDirectory(prefix="wb-empty-profile-") as temporary:
        if not await inspect_profile(chromium, edge_path, temporary, "Пустой профиль"):
            return 1
    return 0


async def main():
    if sys.platform != "win32":
        print("Проверка предназначена для Windows и Microsoft Edge.")
        return 1
    try:
        edge = find_edge()
        async with async_playwright() as playwright:
            if sys.argv[1:] == ["--compare"]:
                return await compare_profiles(playwright.chromium, edge)
            if sys.argv[1:] == ["--seller"]:
                if not SELLER_PROFILE.is_dir():
                    print("Профиль WB Seller не найден. Сначала запустите "
                          "python -m src.wb_session_experiment --seller")
                    return 1
                return await check_page(
                    playwright.chromium, edge, SELLER_PROFILE, SELLER_URL, "WB Seller"
                )
            if sys.argv[1:]:
                print("Использование: python -m src.wb_browser_check [--compare|--seller]")
                return 1
            return await check_page(playwright.chromium, edge)
    except (Error, OSError):
        print("Не удалось открыть или загрузить страницу. Закройте окна экспериментального "
              "профиля Edge и проверьте подключение к интернету.")
        return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))