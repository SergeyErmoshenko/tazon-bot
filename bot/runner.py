"""Прогон проверки товаров: браузер -> БД -> уведомления подписчикам.

Используется и расписанием (все товары), и командой /check (только товары
запросившего). Один одновременный прогон (_run_lock).

Порядок прогона продиктован памятью ноутбука (см. config: свободно ~2 ГБ, а
Chrome на двух вкладках ест 3,2 ГБ): товары идут СТРОГО ПО ОДНОМУ, группы
Chrome — по очереди. В любой момент жив максимум один Chrome с одной вкладкой.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from . import config, db, notifier
from .browser import sweep
from .ozon import OzonParser

log = logging.getLogger(__name__)

_run_lock = asyncio.Lock()
_parsers: dict[str, OzonParser] = {}


# --- Chrome-сессии ---------------------------------------------------------------

def _parser_key(store: str) -> str:
    """Ключ Chrome-сессии для магазина. Один объект = один Chrome: у Золотого
    Яблока свой профиль и порт (антибот «палит» общий), у Ozon/WB/Яндекса — общий."""
    return "goldapple" if store == "goldapple" else "main"


def _parser_by_key(key: str) -> OzonParser:
    if key not in _parsers:
        if key == "goldapple":
            _parsers[key] = OzonParser(cdp_port=config.GA_CDP_PORT, profile_dir=config.GA_PROFILE_DIR)
        else:
            _parsers[key] = OzonParser()
    return _parsers[key]


def get_parser(store: str = "ozon") -> OzonParser:
    return _parser_by_key(_parser_key(store))


async def close_parsers() -> None:
    """Остановить весь Chrome бота. Ограничено по времени, убивает деревья процессов."""
    for parser in list(_parsers.values()):
        try:
            await parser.close()
        except Exception:  # noqa: BLE001 — закрытие одного не должно мешать остальным
            log.exception("Не удалось закрыть Chrome (порт %d)", parser.port)
    # добивка: всё, что осиротело (Chrome бота и драйверы Playwright)
    await sweep()


async def janitor_tick() -> None:
    """Страховка каждые 15 мин, только когда прогона нет: добить Chrome бота и
    драйверы, осиротевшие после сбоя. Свежее 2 минут не трогаем — это может быть
    прогон, начавшийся прямо после проверки блокировки."""
    if _run_lock.locked():
        return
    await sweep(min_age_minutes=2)


# --- уведомления ----------------------------------------------------------------

def _escape_html(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _chart_keyboard(product_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="📈 График", callback_data=f"chart:{product_id}")]]
    )


async def _notify_subscribers(bot: Bot, product: db.Product, text: str,
                              with_chart_button: bool = False) -> None:
    markup = _chart_keyboard(product.id) if with_chart_button else None
    for chat_id in db.subscribers(product.id):
        try:
            # parse_mode явный: уведомления могут уходить из вспомогательных
            # скриптов, где у Bot нет HTML-дефолта
            await bot.send_message(chat_id, text, parse_mode="HTML",
                                   link_preview_options={"is_disabled": True},
                                   reply_markup=markup)
        except Exception:  # noqa: BLE001 — один недоступный чат не роняет рассылку
            log.warning("Не доставил уведомление chat_id=%s (product %s)", chat_id, product.sku)


# --- проверка -------------------------------------------------------------------

async def check_product(bot: Bot, product: db.Product) -> str:
    """Проверить один товар: записать точку, уведомить подписчиков о снижении."""
    parser = get_parser(product.store)
    result = await parser.fetch_prices(product.url)

    if result.out_of_stock:
        was_out = db.is_out(product.id)
        db.set_out(product.id, True)
        db.reset_fail(product.id)
        if not was_out:
            title = (product.title or product.display_url).strip()
            await _notify_subscribers(
                bot, product,
                f"🚫 Товар закончился:\n<b>{_escape_html(title)}</b>\nНапишу, когда появится снова.",
                with_chart_button=False,
            )
        return "out"

    # товар снова в наличии — сообщаем один раз
    if result.ok and db.is_out(product.id):
        db.set_out(product.id, False)
        title = (product.title or product.display_url).strip()
        eff = notifier.effective_price(result.price, result.card_price)
        price_str = f" Цена: {eff:,} ₽".replace(",", " ") if eff else ""
        await _notify_subscribers(
            bot, product,
            f"✅ Товар снова в наличии!{_escape_html(price_str)}\n<b>{_escape_html(title)}</b>\n{product.display_url}",
        )

    if result.blocked:
        fails = db.increment_fail(product.id)
        log.warning("Антибот: %s (подряд %d)", product.url, fails)
        if fails == config.FAIL_ALERT_THRESHOLD:
            await _notify_subscribers(
                bot, product,
                f"⚠️ {fails} прогонов подряд не читается:\n{product.url}\n"
                f"Возможно, товар сняли с продажи или антибот ужесточился.",
            )
        return "blocked"

    if result.error or (result.price is None and result.card_price is None):
        fails = db.increment_fail(product.id)
        log.warning("Ошибка чтения %s: %s (подряд %d)", product.url, result.error, fails)
        if fails == config.FAIL_ALERT_THRESHOLD:
            await _notify_subscribers(
                bot, product,
                f"⚠️ Товар {fails} прогонов подряд без цены:\n{product.url}\n{result.error or 'цена не найдена'}",
            )
        return "error"

    db.reset_fail(product.id)
    if result.title and product.title != result.title:
        db.update_title(product.id, result.title)

    prev = db.get_last_point(product.id)
    db.insert_point(product.id, result.price, result.card_price)

    card_labels = {"ozon": "Цена с Ozon Картой", "goldapple": "Цена в клубе",
                   "wildberries": "Цена с WB Кошельком",
                   "yandex": "Цена с Яндекс Пэй"}
    drops = notifier.detect_drops(
        prev, result.price, result.card_price,
        card_label=card_labels.get(product.store, "Цена"),
    )
    msg = notifier.build_drop_message(product, drops)
    if msg:
        await _notify_subscribers(bot, product, msg, with_chart_button=True)
        log.info("Снижение по %s: %s", product.url, drops)
    return "drop" if drops else "ok"


async def _check_with_timeout(bot: Bot, product: db.Product) -> str:
    """check_product с жёстким потолком времени.

    Если товар завис, его корутина отменяется, а Chrome помечается сломанным:
    следующий товар начнётся с проверки здоровья и перезапуска. Здесь НИЧЕГО не
    ожидается без таймаута — раньше обработчик таймаута сам ждал закрытия Chrome
    и зависал на зомби навсегда вместе со всем прогоном."""
    start = time.monotonic()
    try:
        status = await asyncio.wait_for(check_product(bot, product), timeout=config.PER_PRODUCT_TIMEOUT_S)
    except asyncio.TimeoutError:
        log.warning("Товар %s завис дольше %d с — пропускаю, Chrome будет перезапущен",
                    product.url, config.PER_PRODUCT_TIMEOUT_S)
        get_parser(product.store).mark_broken()
        status = "error"
    except Exception:  # noqa: BLE001 — один товар не должен ронять прогон
        log.exception("Прогон по товару %s упал", product.url)
        status = "error"
    log.info("  sku %s: %s за %.1f с", product.sku, status, time.monotonic() - start)
    return status


_scheduled_runs = 0  # счётчик плановых прогонов: закончившиеся товары
                     # перепроверяем раз в OOS_RECHECK_EVERY прогонов


async def _run_all_inner(bot: Bot, chat_id: int | None) -> str:
    global _scheduled_runs
    products = db.list_user_products(chat_id) if chat_id else db.list_all_products()
    if not products:
        return "Список товаров пуст — кинь мне ссылку на товар Ozon, чтобы добавить."

    # закончившиеся товары открывать каждый час незачем (редирект на поиск
    # детерминирован) — перепроверяем наличие раз в OOS_RECHECK_EVERY прогонов;
    # ручной /check проверяет всё всегда
    include_out = chat_id is not None
    skipped_out = 0
    if not include_out:
        _scheduled_runs += 1
        include_out = _scheduled_runs % config.OOS_RECHECK_EVERY == 0
    if not include_out:
        in_stock = []
        for p in products:
            if db.is_out(p.id):
                skipped_out += 1
            else:
                in_stock.append(p)
        products = in_stock

    stats = {"ok": 0, "drop": 0, "blocked": 0, "error": 0, "out": 0}

    # группы по Chrome-сессии; внутри группы — по одному товару за раз
    groups: dict[str, list[db.Product]] = {}
    for p in products:
        groups.setdefault(_parser_key(p.store), []).append(p)

    started = time.monotonic()
    for key in ("main", "goldapple"):
        group = groups.get(key)
        if not group:
            continue
        for i, product in enumerate(group):
            status = await _check_with_timeout(bot, product)
            stats[status] = stats.get(status, 0) + 1
            if i < len(group) - 1:
                await asyncio.sleep(random.uniform(*config.DELAY_BETWEEN_PRODUCTS))
        # освободить память ДО следующей группы: два Chrome одновременно —
        # это то, что раньше съедало 3,2 ГБ
        await _parser_by_key(key).close()

    summary = (
        f"✅ Проверено {len(products)}: "
        f"снизились {stats.get('drop', 0)}, "
        f"без изменений {stats.get('ok', 0)}, "
        f"закончились {stats.get('out', 0)}, "
        f"антибот {stats.get('blocked', 0)}, "
        f"ошибки {stats.get('error', 0)}"
    )
    if skipped_out:
        summary += f"\n🚫 Пропущены закончившиеся (перепроверка через {config.OOS_RECHECK_EVERY - _scheduled_runs % config.OOS_RECHECK_EVERY} прог.): {skipped_out}"
    log.info("%s (за %.0f с)", summary.splitlines()[0], time.monotonic() - started)
    return summary


async def run_check_all(bot: Bot, chat_id: int | None = None) -> str:
    """Прогон: товары пользователя (chat_id) или все (расписание).

    Закрыт потолком RUN_TIMEOUT_S: чем бы ни закончилась логика прогона, блокировка
    и Chrome будут освобождены."""
    async with _run_lock:
        try:
            return await asyncio.wait_for(_run_all_inner(bot, chat_id), timeout=config.RUN_TIMEOUT_S)
        except asyncio.TimeoutError:
            log.error("Прогон не завершился за %d с — прерываю", config.RUN_TIMEOUT_S)
            return f"⏱ Прогон не завершился за {config.RUN_TIMEOUT_S // 60} мин — прерван"
        finally:
            await close_parsers()
            # сжатие истории: старше COMPRESS_AFTER_DAYS дней — 2 точки в день
            removed = db.compress_old_points(config.COMPRESS_AFTER_DAYS)
            if removed:
                log.info("Сжато точек истории старше %d дней: %d", config.COMPRESS_AFTER_DAYS, removed)


async def resolve_single(raw_url: str) -> tuple[str, str, int] | None:
    """Развернуть короткую ссылку через Chrome (под общим локом, с гашением)."""
    async with _run_lock:
        try:
            return await asyncio.wait_for(get_parser("main").resolve(raw_url), timeout=90)
        except Exception:  # noqa: BLE001
            log.exception("Не удалось развернуть ссылку %s", raw_url)
            return None
        finally:
            await close_parsers()


async def run_single(bot: Bot, product: db.Product) -> tuple[str, db.Product]:
    """Проверка одного товара (при добавлении) под общим локом.

    Возвращает (статус, свежий Product). Тоже гасит Chrome по завершении.
    """
    async with _run_lock:
        try:
            status = await _check_with_timeout(bot, product)
            product = db.get_product(product.id) or product
            if status == "ok" and not product.title:
                title = await asyncio.wait_for(
                    get_parser(product.store).fetch_title(product.url), timeout=60
                )
                if title:
                    db.update_title(product.id, title)
                    product = db.get_product(product.id) or product
            return status, product
        finally:
            await close_parsers()
