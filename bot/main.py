"""Точка входа: Telegram-бот + планировщик в одном процессе.

Запуск: python -m bot.main
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import time

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from . import config, db
from .handlers import setup_router
from .scheduler import create_scheduler

log = logging.getLogger("main")


def setup_logging() -> None:
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    if any(isinstance(h, logging.FileHandler) for h in logging.getLogger().handlers):
        return  # уже настроено (вызывают и вспомогательные скрипты)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    file_handler = logging.FileHandler(config.LOGS_DIR / "bot.log", encoding="utf-8")
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(fmt)
    root.addHandler(stream_handler)


def heartbeat() -> None:
    """Отметка «бот жив» — её проверяет супервизор (scripts/health_tick.ps1).

    Если процесс есть, а отметка не обновляется — завис event loop, и такое
    состояние само не проходит: бота нужно перезапустить снаружи."""
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        config.HEARTBEAT_PATH.write_text(str(time.time()), encoding="ascii")
    except Exception:  # noqa: BLE001 — отметка не должна ронять бот
        log.exception("не смог записать heartbeat")


async def main() -> None:
    setup_logging()
    heartbeat()
    log.info("=== Запуск бота (pid %s) ===", os.getpid())
    config.settings = config.load_settings()
    settings = config.settings

    db.init_db()
    orphans = db.backfill_subscriptions(settings.admin_chat_id)
    if orphans:
        log.info("Подписал %d товаров без подписчиков на владельца бота", orphans)
    log.info("Старт: chat_id=%s, проверки=%s", settings.admin_chat_id, settings.check_times)

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    log.info("Бот создан")
    try:
        await bot.set_my_commands([
            BotCommand(command="list", description="Мой список товаров и графики"),
            BotCommand(command="check", description="Проверить мои товары прямо сейчас"),
            BotCommand(command="del", description="Удалить товар (или /del <ссылка>)"),
            BotCommand(command="help", description="Как пользоваться ботом"),
        ])
        log.info("Меню команд зарегистрировано")
    except Exception as exc:  # noqa: BLE001 — сеть моргнула: не валим старт, меню доедет в следующий раз
        log.warning("set_my_commands не прошёл (%r) — продолжаю без меню", exc)

    dp = Dispatcher()
    dp.include_router(setup_router())

    scheduler = create_scheduler(bot)
    # страховка каждые 15 мин: убрать Chrome бота, осиротевший после сбоя
    from .runner import close_parsers, janitor_tick
    scheduler.add_job(janitor_tick, "interval", minutes=15, id="janitor",
                      max_instances=1, coalesce=True)
    scheduler.add_job(heartbeat, "interval", seconds=60, id="heartbeat",
                      max_instances=1, coalesce=True)
    await janitor_tick()  # и сразу почистить наследие прошлого сеанса
    scheduler.start()
    log.info("Планировщик запущен, стартую поллинг")

    try:
        await dp.start_polling(bot, allowed_updates=["message", "callback_query"])
    finally:
        log.info("Остановка бота: гашу планировщик и Chrome")
        scheduler.shutdown(wait=False)
        try:
            # закрытие ограничено по времени изнутри; потолок сверху — чтобы
            # остановка не зависла (при закрытии окна консоли процесс умирал
            # только через 5 с принудительно, с кодом 0xC000013A)
            await asyncio.wait_for(close_parsers(), timeout=120)
        except Exception:  # noqa: BLE001
            log.exception("Не удалось аккуратно закрыть Chrome при остановке")
        try:
            await asyncio.wait_for(bot.session.close(), timeout=10)
        except Exception:  # noqa: BLE001
            pass
        log.info("=== Бот остановлен ===")


if __name__ == "__main__":
    exit_code = 0
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
    except Exception:  # noqa: BLE001 — непойманная ошибка должна попасть в лог-файл
        logging.getLogger("main").exception("Критическая ошибка — бот завершается")
        exit_code = 1
    sys.exit(exit_code)
