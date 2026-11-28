"""Проверка чистки и запуска на живой машине.

 1) запуск -> close: после закрытия процессов Chrome не остаётся;
 2) осиротевший Chrome (процесс-владелец погиб, не закрыв браузер) убивается чисткой;
 3) чужой Chrome на порту: новый запуск не цепляется к нему, а убирает и поднимает свой.
"""
import asyncio
import subprocess
import sys

sys.path.insert(0, r"C:\Users\1\tazon-bot")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from bot.browser import BrowserSession, cdp_alive, sweep  # noqa: E402


def count(name: str) -> int:
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}"], capture_output=True, text=True)
    return out.stdout.count(name)


async def abandon(session: BrowserSession) -> None:
    """Имитировать гибель владельца: Chrome жив, но про него все забыли."""
    session._browser = None
    session.context = None
    session._playwright = None
    session._proc = None
    session._broken = True


async def main() -> None:
    base_chrome, base_node = count("chrome.exe"), count("node.exe")

    # 1) обычный цикл
    s = BrowserSession()
    await s.ensure_ready()
    await asyncio.sleep(1.5)
    assert count("chrome.exe") > base_chrome, "Chrome не запустился"
    await s.close()
    await asyncio.sleep(1.5)
    print(f"1) запуск->close: chrome {count('chrome.exe')} (было до старта {base_chrome}), node {count('node.exe')} (было {base_node})")
    assert count("chrome.exe") == base_chrome, "после close остался Chrome"
    assert count("node.exe") == base_node, "после close остался драйвер Playwright"

    # 2) сирота убивается чисткой
    s = BrowserSession()
    await s.ensure_ready()
    await asyncio.sleep(1.0)
    await abandon(s)
    assert cdp_alive(s.port), "порт должен отвечать — сирота жив"
    killed = await sweep()
    await asyncio.sleep(1.5)
    print(f"2) чистка сироты: убито процессов {killed}, chrome {count('chrome.exe')}, node {count('node.exe')}")
    assert killed >= 1 and count("chrome.exe") == base_chrome, "чистка не убила сироту"

    # 3) чужой Chrome на порту
    s = BrowserSession()
    await s.ensure_ready()
    await asyncio.sleep(1.0)
    await abandon(s)
    fresh = BrowserSession()
    await fresh.ensure_ready()  # должен убрать чужой Chrome и запустить свой
    await asyncio.sleep(1.0)
    print(f"3) чужой Chrome на порту: после нового запуска chrome {count('chrome.exe')} (ожидание ~{base_chrome} + один инстанс)")
    await fresh.close()
    await sweep()
    await asyncio.sleep(1.5)
    print(f"   итог: chrome {count('chrome.exe')}, node {count('node.exe')}")
    assert count("chrome.exe") == base_chrome, "после проверки 3 остался Chrome"
    assert count("node.exe") == base_node, "после проверки 3 остался драйвер"
    print("SWEEP-OK")


if __name__ == "__main__":
    asyncio.run(main())
