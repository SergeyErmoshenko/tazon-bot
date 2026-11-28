# Установка на Windows-ноутбук

## 1. Python

1. Скачай Python 3.12+ с [python.org](https://www.python.org/downloads/).
2. При установке поставь галочку **"Add python.exe to PATH"**.
3. Проверь в cmd: `python --version` → 3.12+.

## 2. Проект

```bat
cd C:\Users\1\tazon-bot
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

Браузер — обычный установленный Google Chrome; отдельно ничего качать не нужно.

## 3. Токен бота и chat_id

1. В Telegram у [@BotFather](https://t.me/BotFather): `/newbot` → токен вида `123456:AA...`.
2. Свой числовой id — у [@userinfobot](https://t.me/userinfobot).
3. Скопируй `.env.example` → `.env` и впиши `BOT_TOKEN` и `ADMIN_CHAT_ID`.

Пользоваться ботом может любой, кто ему напишет: у каждого свой список товаров
и свои уведомления.

## 4. Первый запуск и проверка

Парсер без бота, на живой карточке:

```bat
.venv\Scripts\python.exe -X utf8 -m bot.ozon_check "https://www.ozon.ru/product/xxxxxxx/"
```

- `ok: True` и цены на месте — всё работает;
- `out: True` — товар закончился;
- `blocked: True` — антибот (для Золотого Яблока помогнет сброс `data\ga-profile`,
  для Яндекс Маркета — `scripts\yam_manual.py`: открыть, пройти капчу, Enter);
- `error` — проверь интернет/VPN.

Ручной запуск в видимом окне (для отладки): `scripts\start.bat`.

## 5. Автозапуск и управление

Задачи планировщика создаёт один скрипт (можно запускать повторно):

```bat
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\setup_task.ps1
scripts\restart.bat
```

- **`tazon-bot`** — запуск при входе в систему. Работает **без окна консоли**
  (вывод — в `logs\console.*.log`). Без лимита времени. Если бот упал —
  планировщик перезапустит его через минуту.
- **`tazon-chrome-watchdog`** — каждые 5 минут убирает зависшие браузеры бота.

Команды:

| Что | Как |
|---|---|
| перезапустить | `scripts\restart.bat` |
| остановить (и не давать подняться самому) | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\stop_bot.ps1` |
| снова запустить после остановки | `scripts\restart.bat` |
| посмотреть состояние | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\diag_state.ps1` |

Чтобы бот поднимался сам после включения ноутбука, включи автовход в систему.

## 6. Питание

Пока ноутбук спит — проверок нет. В «Электропитании»: «Сон» → **Никогда**
(экран гасить можно). Пропущенные проверки не страшны: история продолжится.

## 7. Если Chrome падает или виснет

Главное ограничение — память: для работы нужно **~1,5 ГБ свободной ОЗУ**
(проверка идёт по одному товару за раз, ровно чтобы в это уложиться). Замер:

```bat
.venv\Scripts\python.exe -X utf8 scripts\mem_cycle.py
```

Если «минимум свободной ОЗУ» опускается ниже ~500 МБ — закрой лишние программы
на ноутбуке. Убирать зависшие браузеры вручную не нужно: бот делает это сам
после каждого прогона, watchdog — каждые 5 минут. Свой личный Chrome они не трогают.

## Куда что пишется

- `data\monitor.db` — товары и история цен;
- `data\browser-profile\`, `data\ga-profile\` — профили Chrome бота (не удаляй:
  там куки, благодаря которым магазины пускают бота);
- `logs\bot.log` — журнал; `logs\console.*.log` — вывод при скрытом запуске.
