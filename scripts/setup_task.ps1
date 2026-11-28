# Задачи планировщика Windows для бота (идемпотентно — можно запускать повторно).
#
#   tazon-bot       — запуск бота при входе в систему, БЕЗ окна консоли (run_bot.ps1).
#                     • без лимита времени: у задач, созданных по умолчанию, планировщик
#                       убивает процесс через 72 часа — бот умирал бы каждые трое суток;
#                     • без остановки на батарее (по умолчанию задача на батарее стопорится).
#   tazon-watchdog  — супервизор: каждые 5 минут (health_tick.ps1) убирает зависшие
#                     Chrome бота и перезапускает самого бота, если тот погиб или завис.
#                     Полностью без окна (wscript).
#
# Запуск: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\setup_task.ps1
# Бот при этом должен быть остановлен (stop_bot.ps1), иначе переписывается определение
# выполняющейся задачи.
$root = Split-Path -Parent $PSScriptRoot
$scripts = Join-Path $root 'scripts'
$user = $env:USERNAME

$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

# --- бот ---
$psArgs = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"{0}`"" -f (Join-Path $scripts 'run_bot.ps1')
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $psArgs
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'tazon-bot' -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Force -Description 'Бот мониторинга цен (tazon-bot)' | Out-Null

# --- супервизор ---
$wdArgs = '"{0}" "{1}"' -f (Join-Path $scripts 'run_hidden.vbs'), (Join-Path $scripts 'health_tick.ps1')
$wdAction = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument $wdArgs
# Длительность повтора не задаём: явное «бесконечно» (TimeSpan.MaxValue) планировщик
# отвергает с 0x80041318, а без параметра повтор и так бессрочный.
$wdTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes 5)
$wdSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 4) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'tazon-watchdog' -Action $wdAction -Trigger $wdTrigger `
    -Settings $wdSettings -Principal $principal -Force -Description 'Супервизор бота tazon-bot' | Out-Null

# устаревшая задача чистки Chrome — заменена супервизором
if (Get-ScheduledTask -TaskName 'tazon-chrome-watchdog' -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName 'tazon-chrome-watchdog' -Confirm:$false
}

# --- показать результат ---
foreach ($name in 'tazon-bot', 'tazon-watchdog') {
    $t = Get-ScheduledTask -TaskName $name
    $s = $t.Settings
    "{0}: State={1} Limit={2} Battery(allow={3}, stop={4}) Action={5} {6}" -f `
        $name, $t.State, $s.ExecutionTimeLimit, (-not $s.DisallowStartOnBatteries), $s.StopIfGoingOnBatteries, `
        $t.Actions[0].Execute, $t.Actions[0].Arguments
}
