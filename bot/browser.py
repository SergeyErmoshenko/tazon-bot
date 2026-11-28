"""Жизненный цикл Chrome бота: запуск, проверка здоровья, закрытие, гарантированное убийство.

Инварианты (нарушение любого из них уже приводило к многочасовым зависаниям):
- один объект = один Chrome (порт + профиль). Раньше на один Chrome приходилось
  три объекта (ozon/wildberries/yandex), и перезапуск одного ронял вкладки остальных;
- объектом пользуется строго одна задача за разом (runner сериализует товары);
- КАЖДОЕ ожидание ограничено по времени: зомби-Chrome (порт отвечает, команды не
  выполняются) не может повесить прогон;
- разбор всегда заканчивается гарантированным убийством дерева процессов, даже если
  "аккуратное" закрытие зависло;
- никаких блокирующих вызовов в event loop (taskkill/powershell — в отдельном потоке).
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from . import config

log = logging.getLogger(__name__)

def cdp_alive(port: int) -> bool:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2)
        return True
    except Exception:  # noqa: BLE001
        return False


async def bounded(coro, timeout: float, default=None):
    """await с жёстким таймаутом. Ошибка или таймаут -> default.

    CancelledError не глотает: внешняя отмена (таймаут на товар) должна проходить.
    """
    try:
        return await asyncio.wait_for(coro, timeout)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 — таймаут или умершее соединение
        return default


def sweep_processes(profile: str = "", min_age_minutes: int = 0,
                    include_drivers: bool = True, timeout: float = 90) -> int:
    """Синхронно: убить Chrome бота и осиротевшие драйверы Playwright через
    scripts/kill_bot_chrome.ps1. Возвращает число убитых процессов."""
    if sys.platform != "win32":
        return 0
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(config.PROJECT_ROOT / "scripts" / "kill_bot_chrome.ps1"),
            "-MinAgeMinutes", str(min_age_minutes)]
    if profile:
        args += ["-Profile", profile]
    if not include_drivers:
        args.append("-NoDrivers")
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return int((r.stdout or "").strip().splitlines()[-1])
    except Exception:  # noqa: BLE001 — чистка не должна ронять callers
        return 0


async def sweep(profile: str = "", min_age_minutes: int = 0, include_drivers: bool = True) -> int:
    return await asyncio.to_thread(sweep_processes, profile, min_age_minutes, include_drivers)


def _kill_tree_sync(pid: int) -> None:
    """taskkill /F /T: процесс и все его потомки (TerminateProcess — без диалогов WER)."""
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True, check=False, timeout=30)
    except Exception:  # noqa: BLE001
        pass


class BrowserSession:
    """Один Chrome: порт + профиль. См. инварианты модуля."""

    def __init__(self, cdp_port: int | None = None, profile_dir: Path | None = None) -> None:
        self.port = cdp_port or config.CDP_PORT
        self.profile_dir = profile_dir or config.BROWSER_PROFILE_DIR
        self._playwright = None
        self._browser = None
        self.context = None
        self._proc: subprocess.Popen | None = None
        self._broken = True           # True: перед использованием нужен (пере)запуск
        self._wipe_profile = False    # True: при следующем запуске стереть профиль
        self._lock = asyncio.Lock()

    # --- состояние -------------------------------------------------------------

    def mark_broken(self) -> None:
        """Следующее использование перезапустит Chrome (вызывается после сбоя/зависания)."""
        self._broken = True

    def request_profile_wipe(self) -> None:
        """Антибот «спалил» профиль: при следующем запуске начать с чистого."""
        self._broken = True
        self._wipe_profile = True

    # --- публичный API -----------------------------------------------------------

    async def ensure_ready(self) -> None:
        """Живое подключение к ЗДОРОВОМУ Chrome; иначе RuntimeError. Всё ограничено по времени."""
        async with self._lock:
            if not self._broken:
                if await self._probe():
                    return
                log.warning("Chrome (порт %d) не отвечает на проверку здоровья — перезапускаю", self.port)
            await self._teardown()
            if self._wipe_profile:
                self._wipe_profile = False
                shutil.rmtree(self.profile_dir, ignore_errors=True)
                log.warning("Профиль %s сброшен: следующий заход — свежий посетитель", self.profile_dir)
            await self._launch()

    async def close(self) -> None:
        """Закрыть Chrome и остановить драйвер. Ограничено по времени, убивает дерево.

        Повторный вызов для уже закрытого ничего не делает: прогон закрывает группу
        Chrome после её окончания и повторно — в своей страховке finally."""
        async with self._lock:
            self._broken = True
            if self._browser is None and self._playwright is None and self._proc is None:
                return
            await self._teardown()

    async def new_page(self):
        await self.ensure_ready()
        page = await self.context.new_page()
        page.set_default_timeout(config.PRICE_TIMEOUT_MS)
        return page

    @staticmethod
    async def close_page(page) -> None:
        """Закрыть вкладку; зомби-вкладка не может подвесить вызывающего."""
        await bounded(page.close(), 5)

    # --- внутреннее --------------------------------------------------------------

    async def _probe(self) -> bool:
        """Здоровье = реальная CDP-команда отвечает быстро (порт жив ещё не значит)."""
        if self._browser is None or self.context is None:
            return False
        if self._proc is not None and self._proc.poll() is not None:
            return False  # процесс Chrome уже умер
        session = await bounded(self._browser.new_browser_cdp_session(), 4)
        if session is None:
            return False
        try:
            return await bounded(session.send("Browser.getVersion"), 4) is not None
        finally:
            await bounded(session.detach(), 2)

    async def _teardown(self) -> None:
        browser, playwright, proc = self._browser, self._playwright, self._proc
        self._browser = None
        self.context = None
        self._playwright = None
        self._proc = None
        self._broken = True

        # 1) аккуратно: Browser.close — Chrome выходит сам, без диалогов об ошибках
        if browser is not None:
            session = await bounded(browser.new_browser_cdp_session(), 3)
            if session is not None:
                await bounded(session.send("Browser.close"), 3)
            for _ in range(6):  # до 3 с на самостоятельный выход
                if proc is None or proc.poll() is not None:
                    break
                await asyncio.sleep(0.5)

        # 2) гарантированно: дерево Chrome, если ещё жив (в потоке, с таймаутом)
        if proc is not None and proc.poll() is None:
            await asyncio.to_thread(_kill_tree_sync, proc.pid)

        # 3) драйвер Playwright: остановить; если не слушается — убить через чистку
        #    (в момент teardown активен максимум один драйвер: группы Chrome идут по очереди)
        if playwright is not None:
            stopped = await bounded(playwright.stop(), 8, default=False)
            if stopped is False:
                await sweep(str(self.profile_dir))

    async def _launch(self) -> None:
        from playwright.async_api import async_playwright

        self.profile_dir.mkdir(parents=True, exist_ok=True)
        port = self.port

        if cdp_alive(port):
            # Порт отвечает, хотя наш Chrome не запущен: на нём сидит посторонний
            # Chrome — обычно зомби от погибшего процесса бота. Подключаться к
            # нему нельзя (порт жив ещё не значит, что браузер работает) — прибираем.
            log.warning("Порт %d занят посторонним Chrome — завершаю его", port)
            # драйверы Playwright не трогаем: здесь убираем только чужой Chrome
            await sweep(str(self.profile_dir), include_drivers=False)
            for _ in range(10):
                if not cdp_alive(port):
                    break
                await asyncio.sleep(0.5)

        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        proc = subprocess.Popen(self._chrome_args(), creationflags=creationflags)
        self._proc = proc
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if cdp_alive(port):
                break
            if proc.poll() is not None:
                self._proc = None
                raise RuntimeError(f"Chrome умер при старте, код {proc.returncode}")
            await asyncio.sleep(0.5)
        else:
            self._proc = None
            await asyncio.to_thread(_kill_tree_sync, proc.pid)
            raise RuntimeError("CDP-порт Chrome не поднялся за 30 с")

        playwright = await bounded(async_playwright().start(), 20)
        if playwright is None:
            self._proc = None
            await asyncio.to_thread(_kill_tree_sync, proc.pid)
            raise RuntimeError("драйвер Playwright не стартует")
        browser = await bounded(playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}"), 20)
        if browser is None:
            self._proc = None
            await bounded(playwright.stop(), 5)
            await asyncio.to_thread(_kill_tree_sync, proc.pid)
            raise RuntimeError("Chrome поднялся, но не отвечает по CDP")

        self._playwright = playwright
        self._browser = browser
        context = browser.contexts[0] if browser.contexts else await bounded(browser.new_context(), 10)
        if context is None:
            await self._teardown()
            raise RuntimeError("нет контекста браузера")
        self.context = context
        self._broken = False
        log.info("Chrome готов (порт %d)", port)

    def _chrome_args(self) -> list[str]:
        features = ["CalculateNativeWinOcclusion"]
        args = [
            config.CHROME_PATH,
            f"--remote-debugging-port={self.port}",
            f"--user-data-dir={self.profile_dir}",
            # Окно уводится за экран: его не видно, и его нельзя случайно закрыть.
            "--start-minimized",
            "--window-position=-32000,-32000",
            # Без диалогов об ошибках: упавший процесс Chrome уходит молча и не
            # ждёт клика (модальное окно блокировало весь инстанс).
            "--noerrdialogs",
            "--disable-breakpad",
            "--disable-crash-reporter",
            "--hide-crash-restore-bubble",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--mute-audio",
            "--disable-gpu",
        ]
        args.append(f"--disable-features={','.join(features)}")
        args.append("about:blank")
        return args
