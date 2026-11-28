"""Замер памяти во время полного прогона: хватает ли ноутбуку памяти для Chrome.

Запуск на ноутбуке (бот должен быть остановлен, чтобы не делить порт/профиль):
    .venv\\Scripts\\python.exe -X utf8 scripts\\mem_cycle.py [--env KEY=VALUE ...]

--env задаёт переменную окружения ДО импорта config (сценарии замера), например:
    --env PER_PRODUCT_TIMEOUT_S=60

Каждые 0.5 с сэмплирует свободную ОЗУ, свободный commit и суммарную память
процессов chrome.exe; параллельно (реже) — раскладку процессов Chrome по типам.
"""
import asyncio
import ctypes
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from ctypes import wintypes

sys.path.insert(0, r"C:\Users\1\tazon-bot")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MB = 1024 * 1024
DB = r"C:\Users\1\tazon-bot\data\monitor.db"

kernel32 = ctypes.windll.kernel32
psapi = ctypes.windll.psapi


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


class PMC_EX(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC_EX), wintypes.DWORD]


def sample() -> dict:
    ms = MEMORYSTATUSEX()
    ms.dwLength = ctypes.sizeof(ms)
    kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
    ws = commit = n = 0
    invalid = ctypes.c_void_p(-1).value
    snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)
    if snap and snap != invalid:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(pe)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if pe.szExeFile.lower() == "chrome.exe":
                n += 1
                h = kernel32.OpenProcess(0x1000, False, pe.th32ProcessID)
                if h:
                    pm = PMC_EX()
                    pm.cb = ctypes.sizeof(pm)
                    if psapi.GetProcessMemoryInfo(h, ctypes.byref(pm), pm.cb):
                        ws += pm.WorkingSetSize
                        commit += pm.PrivateUsage
                    kernel32.CloseHandle(h)
            ok = kernel32.Process32NextW(snap, ctypes.byref(pe))
        kernel32.CloseHandle(snap)
    return {"t": time.monotonic(), "phys": ms.ullAvailPhys, "commit": ms.ullAvailPageFile,
            "chrome_n": n, "chrome_ws": ws, "chrome_commit": commit}


PS_TYPES = (
    "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | ForEach-Object { "
    "if ($_.CommandLine -match '--type=([a-z-]+)') { $t = $Matches[1] } else { $t = 'browser' }; "
    "Write-Output ($t + '|' + $_.WorkingSetSize) }"
)
types_log: list[dict] = []


def types_once() -> None:
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", PS_TYPES],
                           capture_output=True, text=True, timeout=25)
        counts: dict[str, int] = {}
        ws: dict[str, int] = {}
        for line in r.stdout.splitlines():
            name, _, size = line.partition("|")
            if not name:
                continue
            counts[name] = counts.get(name, 0) + 1
            ws[name] = ws.get(name, 0) + (int(size) if size.isdigit() else 0)
        if counts:
            types_log.append({"t": time.monotonic(), "counts": counts, "ws": ws})
    except Exception:  # noqa: BLE001 — раскладка — вспомогательные данные
        pass


def types_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        types_once()
        time.sleep(1.5)


def dump_prices() -> list[str]:
    rows = []
    try:
        c = sqlite3.connect(DB)
        for store, price, card in c.execute(
            "SELECT p.store, pp.price, pp.card_price FROM products p JOIN price_points pp "
            "ON pp.id = (SELECT id FROM price_points WHERE product_id = p.id ORDER BY id DESC LIMIT 1) "
            "ORDER BY p.id"
        ):
            rows.append(f"{store}:{price}:{card}")
    except Exception:  # noqa: BLE001
        pass
    return rows


def main() -> None:
    args = sys.argv[1:]
    for i, arg in enumerate(args):
        if arg == "--env" and i + 1 < len(args):
            key, _, value = args[i + 1].partition("=")
            os.environ[key] = value

    from aiogram import Bot
    from bot import config, runner

    overrides = [args[i + 1] for i, arg in enumerate(args) if arg == "--env"]
    print("ПЕРЕКЛЮЧАТЕЛИ:", " ".join(overrides) if overrides else "нет (конфиг по умолчанию)")
    logging.basicConfig(level=logging.WARNING)
    config.settings = config.load_settings()

    base = sample()
    print(f"ДО прогона: свободно ОЗУ {base['phys'] / MB:.0f} МБ, commit {base['commit'] / MB:.0f} МБ, "
          f"chrome x{base['chrome_n']}")

    samples: list[dict] = []
    stop = threading.Event()

    def loop() -> None:
        while not stop.is_set():
            samples.append(sample())
            time.sleep(0.5)

    threading.Thread(target=loop, daemon=True).start()
    threading.Thread(target=types_loop, args=(stop,), daemon=True).start()

    async def run() -> str:
        bot = Bot(token=config.settings.bot_token)
        try:
            return await runner.run_check_all(bot)
        finally:
            await bot.session.close()

    t0 = time.monotonic()
    summary = asyncio.run(run())
    elapsed = time.monotonic() - t0
    time.sleep(1.0)
    stop.set()
    time.sleep(0.2)

    lo_phys = min(samples, key=lambda s: s["phys"])
    lo_commit = min(samples, key=lambda s: s["commit"])
    peak_n = max(samples, key=lambda s: s["chrome_n"])
    peak_ws = max(samples, key=lambda s: s["chrome_ws"])
    peak_commit = max(samples, key=lambda s: s["chrome_commit"])
    print(f"ИТОГ: прогон {elapsed:.0f} с | {summary.splitlines()[0]}")
    print(f"  минимум свободной ОЗУ:     {lo_phys['phys'] / MB:.0f} МБ  (на {lo_phys['t'] - t0:.0f}-й с)")
    print(f"  минимум свободного commit: {lo_commit['commit'] / MB:.0f} МБ  (на {lo_commit['t'] - t0:.0f}-й с)")
    print(f"  максимум chrome:          x{peak_n['chrome_n']} процессов, "
          f"рабочий набор {peak_ws['chrome_ws'] / MB:.0f} МБ, commit {peak_commit['chrome_commit'] / MB:.0f} МБ")
    if types_log:
        names = sorted({k for s in types_log for k in s["counts"]})
        peak = max(types_log, key=lambda s: sum(s["ws"].values()))
        print("  раскладка Chrome на пике: " + ", ".join(
            f"{n} x{peak['counts'].get(n, 0)} ({peak['ws'].get(n, 0) / MB:.0f} МБ)" for n in names))
        print("  максимум по типам:        " + ", ".join(
            f"{n} x{max(s['counts'].get(n, 0) for s in types_log)}" for n in names))
    print("  цены после прогона: " + " ".join(dump_prices()))
    print("  t(с)  ОЗУ свободно  commit свободно  chrome  ws МБ")
    last = -99
    for s in samples:
        rel = s["t"] - t0
        if rel - last >= 5 or s is samples[-1]:
            print(f"  {rel:4.0f}  {s['phys'] / MB:12.0f}  {s['commit'] / MB:14.0f}  {s['chrome_n']:6d}  {s['chrome_ws'] / MB:6.0f}")
            last = rel


if __name__ == "__main__":
    main()
