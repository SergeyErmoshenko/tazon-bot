# Супервизор бота. Запускается планировщиком каждые 5 минут, без окна.
#
# Работает независимо от самого бота — поэтому поднимает его и тогда, когда
# процесс погиб, и тогда, когда он завис. (Штатный «перезапуск при сбое»
# планировщика задач не сработал в проверке — на него не полагаемся.)
#
#   1) убивает зависшие Chrome бота (старше 15 минут) и осиротевшие драйверы Playwright;
#   2) процессов бота нет        -> запустить задачу;
#      процесс есть, но «пульс» (data\heartbeat) не обновляется дольше 10 минут
#                                 -> event loop завис: убить и запустить заново.
# Если бот остановлен намеренно (stop_bot.ps1 отключает задачу) — не вмешивается.
# StaleSeconds — порог «пульса» (по умолчанию 10 минут).
param([int]$StaleSeconds = 600)

$root = Split-Path -Parent $PSScriptRoot

& (Join-Path $PSScriptRoot 'kill_bot_chrome.ps1') -MinAgeMinutes 15 | Out-Null

$task = Get-ScheduledTask -TaskName 'tazon-bot' -ErrorAction SilentlyContinue
if (-not $task -or $task.State -eq 'Disabled') { exit 0 }

$procs = @(Get-CimInstance Win32_Process | Where-Object {
    $_.Name -eq 'python.exe' -and ([string]$_.CommandLine) -match 'bot\.main'
})

$reason = $null
if ($procs.Count -eq 0) {
    $reason = 'процессов бота нет'
} else {
    $hb = Join-Path $root 'data\heartbeat'
    $age = $null
    if (Test-Path $hb) { $age = (Get-Date) - (Get-Item $hb).LastWriteTime }
    if (-not $age -or $age.TotalSeconds -gt $StaleSeconds) {
        $procs | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        $mins = if ($age) { [math]::Round($age.TotalMinutes) } else { '?' }
        $reason = "бот завис: пульс не обновлялся $mins мин"
    }
}

if ($reason) {
    # «end» снимает зависший экземпляр задачи, иначе новый запуск игнорируется
    schtasks /end /tn tazon-bot 2>$null | Out-Null
    Start-Sleep -Seconds 1
    schtasks /run /tn tazon-bot 2>$null | Out-Null
    $line = "{0:yyyy-MM-dd HH:mm:ss} перезапуск бота: {1}" -f (Get-Date), $reason
    Add-Content -Path (Join-Path $root 'logs\watchdog.log') -Value $line -Encoding UTF8
    Write-Output $line
}
