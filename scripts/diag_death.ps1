# Почему умер процесс бота: журнал планировщика, питание, настройки задачи (только чтение).
# Запуск: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\diag_death.ps1 [-Hours 12]
param([int]$Hours = 12)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$since = (Get-Date).AddHours(-$Hours)

"=== Время: " + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + "  окно: последние $Hours ч ==="

"--- настройки задачи tazon-bot ---"
$t = Get-ScheduledTask -TaskName 'tazon-bot' -ErrorAction SilentlyContinue
if ($t) {
    $s = $t.Settings
    "State={0}  ExecutionTimeLimit={1}  MultipleInstances={2}  RestartCount={3}  RestartInterval={4}" -f $t.State, $s.ExecutionTimeLimit, $s.MultipleInstances, $s.RestartCount, $s.RestartInterval
    "Priority={0}  Hidden={1}  AllowOnBatteries={2}  StopOnBatteries={3}  WakeToRun={4}" -f $s.Priority, $s.Hidden, $s.DisallowStartOnBatteries, $s.StopIfGoingOnBatteries, $s.WakeToRun
    "Action={0} {1}" -f $t.Actions[0].Execute, $t.Actions[0].Arguments
    "Principal: user={0} logon={1} runlevel={2}" -f $t.Principal.UserId, $t.Principal.LogonType, $t.Principal.RunLevel
} else { "tazon-bot : НЕТ" }

"--- планировщик: события tazon-bot за окно ---"
try {
    $ev = Get-WinEvent -FilterHashtable @{ LogName = 'Microsoft-Windows-TaskScheduler/Operational'; StartTime = $since } -ErrorAction Stop |
        Where-Object { $_.Message -match 'tazon' }
    if (-not $ev) { "событий нет" }
    $ev | Sort-Object TimeCreated | ForEach-Object {
        $m = ($_.Message -replace '\s+', ' ')
        if ($m.Length -gt 210) { $m = $m.Substring(0, 210) + '…' }
        "{0:MM-dd HH:mm:ss} id={1,-4} {2}" -f $_.TimeCreated, $_.Id, $m
    }
} catch { "журнал недоступен: $($_.Exception.Message)" }

"--- родитель текущего процесса бота ---"
$bots = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'bot\.main' }
foreach ($b in $bots) {
    $par = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $b.ParentProcessId) -ErrorAction SilentlyContinue
    if ($par) {
        $pc = [string]$par.CommandLine; if ($pc.Length -gt 120) { $pc = $pc.Substring(0, 120) + '…' }
        "python pid={0} start={1:MM-dd HH:mm:ss} <- родитель {2} pid={3} start={4:MM-dd HH:mm:ss} {5}" -f $b.ProcessId, $b.CreationDate, $par.Name, $par.ProcessId, $par.CreationDate, $pc
    } else { "python pid={0} <- родитель {1} уже не существует" -f $b.ProcessId, $b.ParentProcessId }
}

"--- питанием/сессией: сон, пробуждение, загрузка, выключение за окно ---"
$ids = 1, 12, 13, 41, 42, 107, 109, 1074, 6005, 6006, 6008, 7001, 7002, 21, 24, 25, 40
try {
    Get-WinEvent -FilterHashtable @{ LogName = 'System'; StartTime = $since; Id = $ids } -ErrorAction Stop |
        Sort-Object TimeCreated | ForEach-Object {
            $m = ($_.Message -replace '\s+', ' ')
            if ($m.Length -gt 120) { $m = $m.Substring(0, 120) + '…' }
            "{0:MM-dd HH:mm:ss} {1,-45} id={2,-5} {3}" -f $_.TimeCreated, $_.ProviderName, $_.Id, $m
        }
} catch { "событий нет: $($_.Exception.Message)" }
