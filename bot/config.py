"""Настройки бота: читаются из .env, с дефолтами.

Модуль безопасен для импорта без .env — ошибки валидации только в load_settings().
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
LOGS_DIR = PROJECT_ROOT / "logs"
DB_PATH = DATA_DIR / "monitor.db"
BROWSER_PROFILE_DIR = DATA_DIR / "browser-profile"
# Отметка «бот жив» (обновляется раз в минуту); её проверяет scripts/health_tick.ps1
HEARTBEAT_PATH = DATA_DIR / "heartbeat"

DEFAULT_CHECK_TIMES = "00:00,01:00,02:00,03:00,04:00,05:00,06:00,07:00,08:00,09:00,10:00,11:00,12:00,13:00,14:00,15:00,16:00,17:00,18:00,19:00,20:00,21:00,22:00,23:00"
DEFAULT_JITTER_MINUTES = 15

# Chrome запускается отдельным процессом, Playwright подключается по CDP —
# так браузер не несёт флагов автоматизации и проходит антибот Ozon.
CHROME_PATH = os.getenv(
    "CHROME_PATH",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
)
CDP_PORT = int(os.getenv("CDP_PORT", "9222"))
# ЗЯ со временем «спаливает» общий профиль (свой antibot checking-device) —
# для неё отдельный профиль и порт: свежий посетитель челлендж проходит
GA_CDP_PORT = int(os.getenv("GA_CDP_PORT", "9333"))
GA_PROFILE_DIR = DATA_DIR / "ga-profile"

# Закончившиеся товары перепроверяются раз в столько плановых прогонов
OOS_RECHECK_EVERY = int(os.getenv("OOS_RECHECK_EVERY", "6"))
# История старше этого количества дней сжимается до 2 точек в день
COMPRESS_AFTER_DAYS = int(os.getenv("COMPRESS_AFTER_DAYS", "14"))
# Страховочный таймаут на проверку ОДНОГО товара (сек): что бы ни зависло
# внутри (evaluate/goto на зомби-странице), через это время товар
# помечается ошибкой, Chrome перезапускается, прогон продолжается
PER_PRODUCT_TIMEOUT_S = int(os.getenv("PER_PRODUCT_TIMEOUT_S", "180"))
# Страховочный таймаут на весь прогон (сек) — на случай, если сломается сама логика прогона
RUN_TIMEOUT_S = int(os.getenv("RUN_TIMEOUT_S", "3600"))
# Супервизор перезапускает бота, если отметка «жив» старше этого числа секунд
HEARTBEAT_STALE_S = int(os.getenv("HEARTBEAT_STALE_S", "600"))

# --- Память: главное ограничение ноутбука -------------------------------------
# Замер 2026-11-28: на ноутбуке свободно ~2,2 ГБ ОЗУ без бота, а прогон с двумя
# вкладками на двух Chrome ел 3,2 ГБ (35 процессов) — памяти не хватало, Chrome
# падал (исключение 0xe0000008) или замирал. Поэтому товары проверяются СТРОГО
# ПО ОДНОМУ, группы Chrome — по очереди (в любой момент жив максимум один Chrome
# с одной вкладкой): пик 0,9 ГБ, свободной остаётся ~2 ГБ.
# Проверено и отвергнуто (памяти не экономят, только меняют поведение браузера):
# блокировка картинок через CDP и флаг --disable-site-isolation-trials.

# --- Парсер: задержки и ретраи ---
PAGE_TIMEOUT_MS = 30_000          # навигация по карточке
PRICE_TIMEOUT_MS = 15_000         # ожидание виджета цены на загруженной странице
CHALLENGE_WAIT_S = 20             # сколько ждать самопрохождения JS-челленджа Ozon
MAX_RETRIES = 3                   # попыток на товар за прогон
DELAY_BETWEEN_PRODUCTS = (1.0, 2.5)  # пауза между товарами, сек (random)
RETRY_DELAY = (2.5, 5.0)          # кулдаун между попытками
FAIL_ALERT_THRESHOLD = 5          # подряд нечитаемых прогонов -> алерт админу


@dataclass
class Settings:
    bot_token: str
    admin_chat_id: int
    check_times: list[tuple[int, int]] = field(default_factory=list)
    jitter_minutes: int = DEFAULT_JITTER_MINUTES


# Устанавливается один раз в main.py при старте; остальной код берёт отсюда.
settings: Settings | None = None


def require_settings() -> Settings:
    if settings is None:
        raise RuntimeError("Settings не загружены: вызови load_settings() в точке входа")
    return settings


def _parse_check_times(raw: str) -> list[tuple[int, int]]:
    times: list[tuple[int, int]] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        hh, _, mm = part.partition(":")
        hour, minute = int(hh), int(mm or 0)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"Некорректное время проверки: {part!r}")
        times.append((hour, minute))
    if not times:
        raise ValueError("CHECK_TIMES пуст — укажи хотя бы одно время HH:MM")
    return times


def load_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env")
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    admin_raw = os.getenv("ADMIN_CHAT_ID", "").strip()
    if not bot_token:
        raise ValueError("BOT_TOKEN не задан: скопируй .env.example в .env и вставь токен от @BotFather")
    if not admin_raw or not admin_raw.lstrip("-").isdigit():
        raise ValueError("ADMIN_CHAT_ID не задан или не число: узнай свой id у @userinfobot")

    return Settings(
        bot_token=bot_token,
        admin_chat_id=int(admin_raw),
        check_times=_parse_check_times(os.getenv("CHECK_TIMES", DEFAULT_CHECK_TIMES)),
        jitter_minutes=int(os.getenv("JITTER_MINUTES", str(DEFAULT_JITTER_MINUTES))),
    )
