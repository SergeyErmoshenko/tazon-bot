# Проверка супервизора на живую:
#   A) бот погиб (процессов нет)  -> супервизор запускает задачу, бот возвращается;
#   B) бот завис (пульс не обновляется) -> супервизор убивает его и запускает заново.
# Бот должен быть запущен. По завершении бот остаётся working.
# Запуск: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\supervisor_test.ps1
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$root = Split-Path -Parent $PSScriptRoot
$hb = Join-Path $root 'data\heartbeat'

function BotPids { @(Get-CimInstance Win32_Process | Where-Object {
    $_.Name -eq 'python.exe' -and ([string]$_.CommandLine) -match 'bot\.main'
} | ForEach-Object { $_.ProcessId }) }

function WaitBot($oldPids, $seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    do {
        Start-Sleep -Seconds 3
        $now = BotPids
        $changed = ($now.Count -gt 0) -and (@($now | Where-Object { $oldPids -notcontains $_ }).Count -gt 0)
    } while (-not $changed -and (Get-Date) -lt $deadline)
    if ($changed) { $now } else { @() }
}

$pids = BotPids
"старт: бот pid " + ($pids -join ',') + "; пульс обновлён " + $(if (Test-Path $hb) { (Get-Item $hb).LastWriteTime.ToString('HH:mm:ss') } else { 'НЕТ' })
if ($pids.Count -eq 0) { "бот не запущен — сначала scripts\restart.bat"; exit 1 }

# --- A) бот погиб ---
$t0 = Get-Date
$pids | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
Start-Sleep 2
" A) убит: процессов бота " + (BotPids).Count
schtasks /run /tn tazon-watchdog 2>$null | Out-Null
$new = WaitBot $pids 90
$secs = [math]::Round(((Get-Date) - $t0).TotalSeconds)
if ($new.Count -gt 0) { " A) OK: бот вернулся сам за $secs с, pid " + ($new -join ',') } else { " A) ПРОВАЛ: бот не вернулся за $secs с" }

# дождаться, пока новый экземпляр начнёт писать пульс
$deadline = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $deadline) {
    if ((Test-Path $hb) -and (((Get-Date) - (Get-Item $hb).LastWriteTime).TotalSeconds -lt 20)) { break }
    Start-Sleep 3
}
"    пульс обновлён " + (Get-Item $hb).LastWriteTime.ToString('HH:mm:ss')

# --- B) бот завис: порог 1 секунда имитирует переставший обновляться пульс ---
$pids = BotPids
$t0 = Get-Date
& (Join-Path $PSScriptRoot 'health_tick.ps1') -StaleSeconds 1 | Out-Null
$new = WaitBot $pids 90
$secs = [math]::Round(((Get-Date) - $t0).TotalSeconds)
if ($new.Count -gt 0) { " B) OK: зависший бот перезапущен за $secs с, pid " + ($new -join ',') } else { " B) ПРОВАЛ: бот не перезапущен за $secs с" }

"--- logs\watchdog.log ---"
if (Test-Path (Join-Path $root 'logs\watchdog.log')) { Get-Content (Join-Path $root 'logs\watchdog.log') -Encoding UTF8 -Tail 4 }
"итог: процессов бота " + (BotPids).Count
