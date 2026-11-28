"""Проверка жизненного цикла Chrome на ноутбуке: запуск -> есть -> close -> нет.

"""
import asyncio
import subprocess
import sys

sys.path.insert(0, r"C:\Users\1\tazon-bot")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from bot.browser import BrowserSession  # noqa: E402


def count(name: str) -> int:
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}"], capture_output=True, text=True)
    return out.stdout.count(name)


async def main() -> None:
    print(f"до:      chrome={count('chrome.exe')} node={count('node.exe')}")
    s = BrowserSession()
    await s.ensure_ready()
    await asyncio.sleep(2)
    print(f"запущен: chrome={count('chrome.exe')} node={count('node.exe')}")
    assert count("chrome.exe") > 0

    await s.close()
    await asyncio.sleep(2)
    print(f"закрыт:  chrome={count('chrome.exe')} node={count('node.exe')}")
    assert count("chrome.exe") == 0, "Chrome пережил close()!"
    print("LIFECYCLE-OK")


if __name__ == "__main__":
    asyncio.run(main())
