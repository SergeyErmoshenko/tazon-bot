# Диагностика состояния бота на ноутбуке (только чтение).
# Запуск: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\diag_state.ps1 [-Tail 60]
param([int]$Tail = 60)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$root = 'C:\Users\1\tazon-bot'

"=== Время: " + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + " ==="

"--- процессы python/chrome/node ---"
Get-CimInstance Win32_Process |
    Where-Object { $_.Name -in @('python.exe', 'chrome.exe', 'node.exe') } |
    ForEach-Object {
        $cmd = [string]$_.CommandLine
        if ($cmd.Length -gt 110) { $cmd = $cmd.Substring(0, 110) + '…' }
        "{0,-11} pid={1,-6} start={2:MM-dd HH:mm:ss} parent={3,-6} {4}" -f $_.Name, $_.ProcessId, $_.CreationDate, $_.ParentProcessId, $cmd
    }

"--- задачи планировщика ---"
foreach ($task in @('tazon-bot', 'tazon-chrome-watchdog')) {
    $t = Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
    if (-not $t) { "$task : НЕТ"; continue }
    $i = $t | Get-ScheduledTaskInfo
    "{0}: State={1} LastRun={2:MM-dd HH:mm:ss} LastResult={3}" -f $task, $t.State, $i.LastRunTime, $i.LastTaskResult
}

"--- журнал приложения Windows за 48 ч (краши python/chrome/node) ---"
$since = (Get-Date).AddHours(-48)
try {
    Get-WinEvent -FilterHashtable @{ LogName = 'Application'; StartTime = $since; Id = 1000, 1001, 1002 } -ErrorAction Stop |
        Where-Object { $_.Message -match 'python|chrome|node' } |
        Select-Object -First 12 |
        ForEach-Object {
            $m = ($_.Message -replace '\s+', ' ')
            if ($m.Length -gt 330) { $m = $m.Substring(0, 330) + '…' }
            "{0:MM-dd HH:mm:ss} id={1} {2}" -f $_.TimeCreated, $_.Id, $m
        }
} catch { "нет событий / недоступно: $($_.Exception.Message)" }

"--- последние события лога бота (шум планировщика отфильтрован) ---"
$noise = 'bot\.scheduler:|Adding job tentatively|Added job'
Get-Content (Join-Path $root 'logs\bot.log') -Tail 600 -Encoding UTF8 |
    Where-Object { $_ -notmatch $noise } |
    Select-Object -Last $Tail
