"""Жизненный цикл Chrome и прогона: регрессии на зависания и каскады перезапусков.

Браузера нет — проверяются состояния и порядок действий на фейках.
"""
from __future__ import annotations

import asyncio
import pathlib

import pytest

from bot import browser, config, db, runner
from bot.browser import BrowserSession, bounded
from bot.ozon import FetchResult, OzonParser


class FakeSession(BrowserSession):
    """BrowserSession, у которого шаги запуска заменены на запись в журнал."""

    def __init__(self, port: int = 9100, probes=None, launch_error: Exception | None = None):
        super().__init__(cdp_port=port, profile_dir=pathlib.Path(f"fake-profile-{port}"))
        self.calls: list[str] = []
        self.probes = list(probes or [])
        self.launch_error = launch_error

    async def _probe(self) -> bool:
        self.calls.append("probe")
        return self.probes.pop(0) if self.probes else True

    async def _teardown(self) -> None:
        self.calls.append("teardown")
        self._browser = None
        self._broken = True

    async def _launch(self) -> None:
        self.calls.append("launch")
        if self.launch_error:
            raise self.launch_error
        self._browser = object()  # «подключение есть»
        self._broken = False


# --- bounded ------------------------------------------------------------------

def test_bounded_returns_result():
    async def go():
        return 42

    assert asyncio.run(bounded(go(), 1)) == 42


def test_bounded_timeout_gives_default():
    async def hang():
        await asyncio.sleep(30)

    assert asyncio.run(bounded(hang(), 0.05, default="x")) == "x"


def test_bounded_error_gives_default():
    async def boom():
        raise RuntimeError("умерло соединение")

    assert asyncio.run(bounded(boom(), 1, default=None)) is None


def test_bounded_lets_outer_cancellation_through():
    """Внешняя отмена (таймаут на товар) не должна глотаться."""
    async def scenario():
        started = asyncio.Event()

        async def hang():
            started.set()
            await asyncio.sleep(30)

        task = asyncio.create_task(bounded(hang(), 60))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


# --- ensure_ready -----------------------------------------------------------------

def run(coro):
    return asyncio.run(coro)


def test_first_use_launches():
    s = FakeSession()
    run(s.ensure_ready())
    assert s.calls == ["teardown", "launch"]
    assert s._broken is False


def test_healthy_session_is_reused():
    s = FakeSession()
    run(s.ensure_ready())
    s.calls.clear()
    run(s.ensure_ready())
    assert s.calls == ["probe"]  # без перезапуска: вкладкам ничего не угрожает


def test_zombie_is_restarted():
    """Порт жив, но команда не выполняется — Chrome перезапускается."""
    s = FakeSession(probes=[True])
    run(s.ensure_ready())
    s.calls.clear()
    s.probes = [False]  # зомби
    run(s.ensure_ready())
    assert s.calls == ["probe", "teardown", "launch"]
    assert s._broken is False


def test_mark_broken_skips_probe_and_restarts():
    s = FakeSession()
    run(s.ensure_ready())
    s.calls.clear()
    s.mark_broken()
    run(s.ensure_ready())
    assert s.calls == ["teardown", "launch"]


def test_profile_wipe_happens_between_teardown_and_launch(monkeypatch, tmp_path):
    wiped = []
    monkeypatch.setattr(browser.shutil, "rmtree", lambda path, **kw: wiped.append(path))
    s = FakeSession()
    s.profile_dir = tmp_path / "ga-profile"
    s.request_profile_wipe()
    run(s.ensure_ready())
    assert s.calls == ["teardown", "launch"]
    assert wiped == [tmp_path / "ga-profile"]
    # сброс одноразовый
    s.calls.clear()
    run(s.ensure_ready())
    assert s.calls == ["probe"] and wiped == [tmp_path / "ga-profile"]


def test_failed_launch_raises_and_stays_broken():
    s = FakeSession(launch_error=RuntimeError("порт занят"))
    with pytest.raises(RuntimeError):
        run(s.ensure_ready())
    assert s._broken is True
    s.launch_error = None
    run(s.ensure_ready())  # следующая попытка снова запускает
    assert s.calls == ["teardown", "launch", "teardown", "launch"]


# --- fetch_prices ----------------------------------------------------------------

@pytest.fixture()
def no_retry_delay(monkeypatch):
    monkeypatch.setattr(config, "RETRY_DELAY", (0, 0))
    monkeypatch.setattr(config, "MAX_RETRIES", 3)


def parser_with(monkeypatch, fetch, ready=None):
    p = OzonParser(cdp_port=9999, profile_dir=pathlib.Path("x"))
    opened: list[str] = []

    async def default_ready():
        opened.append("ready")

    p.ensure_ready = ready or default_ready
    p._fetcher_for = lambda url: fetch
    return p, opened


def test_fetch_ok_first_try(monkeypatch, no_retry_delay):
    calls = []

    async def fetch(url):
        calls.append(url)
        return FetchResult(url=url, price=100, card_price=90)

    p, opened = parser_with(monkeypatch, fetch)
    res = run(p.fetch_prices("u"))
    assert res.card_price == 90
    assert calls == ["u"] and opened == ["ready"]


def test_fetch_exception_marks_broken_and_restarts_before_retry(monkeypatch, no_retry_delay):
    """После сбоя вкладки Chrome перезапускается (ensure_ready), а не переиспользуется."""
    n = {"i": 0}
    broken_seen = []

    async def fetch(url):
        n["i"] += 1
        if n["i"] <= 2:
            raise RuntimeError("Target page, context or browser has been closed")
        return FetchResult(url=url, price=5, card_price=None)

    async def ready():
        broken_seen.append(p._broken)
        p._broken = False

    p, _ = parser_with(monkeypatch, fetch, ready)
    res = run(p.fetch_prices("u"))
    assert res.price == 5 and n["i"] == 3
    assert broken_seen == [True, True, True]  # каждая попытка начиналась с «сломан»


def test_fetch_chrome_not_starting_is_an_error_not_a_hang(monkeypatch, no_retry_delay):
    calls = []

    async def fetch(url):
        calls.append(url)
        return FetchResult(url=url, price=1)

    async def never_ready():
        raise RuntimeError("Chrome умер при старте, код 21")

    p, _ = parser_with(monkeypatch, fetch, never_ready)
    res = run(p.fetch_prices("u"))
    assert res.ok is False and "chrome not starting" in res.error
    assert calls == []  # к мёртвому браузеру не обращаемся


def test_out_of_stock_is_not_retried(monkeypatch, no_retry_delay):
    calls = []

    async def fetch(url):
        calls.append(url)
        return FetchResult(url=url, out_of_stock=True)

    p, _ = parser_with(monkeypatch, fetch)
    assert run(p.fetch_prices("u")).out_of_stock is True
    assert calls == ["u"]  # редирект детерминирован: три открытия ни к чему


def test_cancellation_marks_broken(monkeypatch, no_retry_delay):
    async def fetch(url):
        raise asyncio.CancelledError()

    p, _ = parser_with(monkeypatch, fetch)
    with pytest.raises(asyncio.CancelledError):
        run(p.fetch_prices("u"))
    assert p._broken is True


# --- runner -----------------------------------------------------------------------

def product(sku, store="ozon", pid=1):
    return db.Product(id=pid, url=f"https://x/{sku}", sku=sku, title=None, is_active=True,
                      fail_count=0, added_at="", store=store)


def test_check_with_timeout_marks_chrome_broken_and_continues(monkeypatch):
    monkeypatch.setattr(config, "PER_PRODUCT_TIMEOUT_S", 0.05)
    fake = FakeSession(port=9222)
    fake._broken = False
    monkeypatch.setitem(runner._parsers, "main", fake)

    async def hung(bot, product_):
        await asyncio.sleep(30)

    monkeypatch.setattr(runner, "check_product", hung)
    assert run(runner._check_with_timeout(None, product(1))) == "error"
    assert fake._broken is True and fake.calls == []  # в обработчике ничего не ожидается


def test_janitor_skips_while_run_is_active(monkeypatch):
    swept = []

    async def sweep(**kw):
        swept.append(kw)

    monkeypatch.setattr(runner, "sweep", sweep)

    async def scenario():
        async with runner._run_lock:
            await runner.janitor_tick()
        assert swept == []
        await runner.janitor_tick()
        assert swept == [{"min_age_minutes": 2}]

    run(scenario())


def test_close_is_idempotent():
    s = FakeSession()
    run(s.ensure_ready())
    s.calls.clear()
    run(s.close())
    run(s.close())
    assert s.calls == ["teardown"] and s._broken is True


def test_close_parsers_closes_everyone_even_if_one_fails(monkeypatch):
    closed = []

    class P:
        port = 1

        def __init__(self, name, fail=False):
            self.name, self.fail = name, fail

        async def close(self):
            closed.append(self.name)
            if self.fail:
                raise RuntimeError("завис")

    monkeypatch.setattr(runner, "_parsers", {"main": P("main", fail=True), "goldapple": P("ga")})

    async def sweep():
        closed.append("sweep")

    monkeypatch.setattr(runner, "sweep", sweep)
    run(runner.close_parsers())
    assert closed == ["main", "ga", "sweep"]


def test_run_checks_one_at_a_time_and_one_chrome_at_a_time(monkeypatch):
    """Товары идут по одному; Chrome основной группы закрывается ДО того, как
    стартует группа Золотого Яблока — иначе на ноутбуке кончается память."""
    events = []

    class Group:
        def __init__(self, name):
            self.name = name
            self.closed = False

        async def close(self):
            if not self.closed:  # как настоящий close(): повторный вызов — no-op
                self.closed = True
                events.append(f"close:{self.name}")

    monkeypatch.setattr(runner, "_parsers", {"main": Group("main"), "goldapple": Group("goldapple")})
    monkeypatch.setattr(config, "DELAY_BETWEEN_PRODUCTS", (0, 0))
    monkeypatch.setattr(runner.db, "list_all_products", lambda: [
        product(1, "ozon", 1), product(2, "wildberries", 2), product(3, "goldapple", 3), product(4, "ozon", 4),
    ])
    monkeypatch.setattr(runner.db, "is_out", lambda pid: False)
    monkeypatch.setattr(runner.db, "compress_old_points", lambda days: 0)

    async def check(bot, p):
        events.append(f"check:{p.sku}")
        return "ok"

    monkeypatch.setattr(runner, "_check_with_timeout", check)
    summary = run(runner.run_check_all(None))
    assert events == ["check:1", "check:2", "check:4", "close:main", "check:3", "close:goldapple"]
    assert "Проверено 4" in summary
