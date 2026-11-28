# Остановить бота: только ЕГО процессы (по командной строке), чужие не трогаются.
#
#   без параметров     — ещё и запретить планировщику автозапуск (бот не поднимется
#                        сам ни после входа в систему, ни после сбоя)
#   -KeepTask          — задачу не отключать (так вызывает restart.bat)
# Запуск: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\stop_bot.ps1 [-KeepTask]
param([switch]$KeepTask)

if (-not $KeepTask) {
    schtasks /change /tn tazon-bot /disable 2>$null | Out-Null
}
# Сначала «end»: задача, остановленная пользователем, не считается «упавшей»
# и планировщик не станет перезапускать её через минуту
schtasks /end /tn tazon-bot 2>$null | Out-Null

$stopped = 0
Get-CimInstance Win32_Process | Where-Object {
    $_.Name -eq 'python.exe' -and ([string]$_.CommandLine) -match 'bot\.main'
} | ForEach-Object {
    try { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $stopped++ } catch {}
}
$chrome = & (Join-Path $PSScriptRoot 'kill_bot_chrome.ps1')
"остановлено процессов бота: $stopped, Chrome/драйверов: $chrome"
