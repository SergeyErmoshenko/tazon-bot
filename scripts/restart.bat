@echo off
rem Перезапуск бота: остановить его процессы (только его) и запустить задачу планировщика.
schtasks /change /tn tazon-bot /enable >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop_bot.ps1" -KeepTask
schtasks /run /tn tazon-bot
echo Bot restarted.
