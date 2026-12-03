"""Ручная проверка сохранения покупательской веб-сессии в отдельном профиле Edge."""

import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
PROFILE = ROOT / ".wb_browser_profile"
SELLER_PROFILE = ROOT / ".wb_seller_browser_profile"
WB_URL = "https://www.wildberries.ru/"
SELLER_URL = "https://seller.wildberries.ru/"


def find_edge() -> Path:
    for variable in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(variable)
        if base:
            candidate = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if candidate.is_file():
                return candidate
    raise FileNotFoundError("Microsoft Edge не найден в стандартных папках Windows.")


def main() -> int:
    if sys.platform != "win32":
        print("Этот эксперимент предназначен для Windows и Microsoft Edge.")
        return 1
    args = sys.argv[1:]
    if args not in ([], ["--seller"]):
        print("Использование: python -m src.wb_session_experiment [--seller]")
        return 1
    is_seller = args == ["--seller"]
    profile = SELLER_PROFILE if is_seller else PROFILE
    url = SELLER_URL if is_seller else WB_URL
    site_name = "WB Seller" if is_seller else "Wildberries"
    try:
        edge = find_edge()
        print(f"Открывается отдельный профиль Edge для {site_name}. Войдите самостоятельно.", flush=True)
        print("Для повторной проверки закройте все окна этого профиля и запустите команду снова.", flush=True)
        process = subprocess.Popen(
            [str(edge), f"--user-data-dir={profile}", "--new-window", url],
            shell=False,
        )
        process.wait()
        return 0
    except (FileNotFoundError, OSError) as exc:
        print(f"Не удалось запустить Edge: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())