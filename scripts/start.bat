@echo off
rem Ручной (видимый) запуск бота — чтобы смотреть вывод в окне.
rem Планировщик запускает бота иначе, без окна: scripts\run_bot.ps1 (setup_task.ps1).
chcp 65001 >nul
cd /d "%~dp0.."
if not exist .env (
    echo [!] Нет .env — скопируй .env.example в .env и заполни BOT_TOKEN и ADMIN_CHAT_ID
    pause
    exit /b 1
)
.venv\Scripts\python.exe -X utf8 -m bot.main
set "RC=%ERRORLEVEL%"
if "%RC%"=="0" exit /b 0
rem «if errorlevel 1» не срабатывает на отрицательных кодах Windows (0xC000...):
rem окно закрывалось молча, и причину было не увидеть
echo [!] Бот завершился с кодом %RC% — подробности в logs\bot.log
pause
exit /b %RC%
