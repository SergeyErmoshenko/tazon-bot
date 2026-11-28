# Тест самовосстановления: убить процессы бота (как при падении) и убедиться,
# что планировщик поднимет их сам — без чьего-либо участия.
# Запуск: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\autorestart_test.ps1
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

function BotProcs {
    @(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -eq 'python.exe' -and ([string]$_.CommandLine) -match 'bot\.main'
    })
}

$before = BotProcs
"до: процессов бота " + $before.Count + " (pid " + (($before | ForEach-Object { $_.ProcessId }) -join ',') + ")"
if ($before.Count -eq 0) { "бот не запущен — сначала scripts\restart.bat"; exit 1 }

$t0 = Get-Date
$before | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-Sleep 3
"через 3 с после убийства: " + (BotProcs).Count

$after = @()
while (((Get-Date) - $t0).TotalSeconds -lt 170) {
    Start-Sleep 5
    $after = BotProcs
    if ($after.Count -gt 0) { break }
}
$secs = [math]::Round(((Get-Date) - $t0).TotalSeconds)
"через $sec с: процессов бота " + $after.Count
$after | ForEach-Object { "  pid=" + $_.ProcessId + " старт=" + $_.CreationDate.ToString('HH:mm:ss') }
$t = Get-ScheduledTask tazon-bot
$i = $t | Get-ScheduledTaskInfo
"задача: State=" + $t.State + " LastRun=" + $i.LastRunTime.ToString('HH:mm:ss') + " LastResult=" + $i.LastTaskResult
if ($after.Count -gt 0) { "AUTORESTART-OK" } else { "AUTORESTART-FAILED: бот не поднялся сам за $secs с" }
