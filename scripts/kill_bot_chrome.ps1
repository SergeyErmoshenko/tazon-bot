# Прицельная чистка процессов БОТА (единая реализация для бота, watchdog'а и рестарта).
#
# Убивает:
#   - chrome.exe с профилем бота (по умолчанию любой профиль под tazon-bot) — вместе с потомками;
#   - node.exe — драйверы Playwright (в командной строке есть "playwright").
# Личный Chrome и другие node/python владельца не трогаются.
#
# Параметры:
#   -Profile <путь>      только Chrome с этим профилем (например ...\data\ga-profile)
#   -MinAgeMinutes <N>   трогать только процессы старше N минут (по умолчанию 0 — любые)
#   -NoDrivers           не трогать драйверы Playwright
# В последней строке выводит число убитых процессов.
param(
    [string]$Profile = '',
    [int]$MinAgeMinutes = 0,
    [switch]$NoDrivers
)

$cutoff = (Get-Date).AddMinutes(-$MinAgeMinutes)
$all = @(Get-CimInstance Win32_Process)

$roots = @($all | Where-Object {
    if ($_.CreationDate -ge $cutoff) { return $false }
    $c = [string]$_.CommandLine
    if (-not $c) { return $false }
    $isChrome = ($_.Name -eq 'chrome.exe') -and ($c.IndexOf('tazon-bot', [StringComparison]::OrdinalIgnoreCase) -ge 0)
    if ($isChrome -and $Profile) {
        $isChrome = $c.IndexOf($Profile, [StringComparison]::OrdinalIgnoreCase) -ge 0
    }
    $isDriver = (-not $NoDrivers) -and ($_.Name -eq 'node.exe') -and ($c.IndexOf('playwright', [StringComparison]::OrdinalIgnoreCase) -ge 0)
    return ($isChrome -or $isDriver)
})

# раскрываем дерево: потомки убитых процессов тоже должны быть остановлены
$ids = New-Object 'System.Collections.Generic.HashSet[int]'
$queue = New-Object System.Collections.Queue
foreach ($r in $roots) { $queue.Enqueue([int]$r.ProcessId) }
while ($queue.Count -gt 0) {
    $id = [int]$queue.Dequeue()
    if ($ids.Add($id)) {
        foreach ($p in $all) { if ([int]$p.ParentProcessId -eq $id) { $queue.Enqueue([int]$p.ProcessId) } }
    }
}

foreach ($id in $ids) {
    try { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue } catch {}
}
$ids.Count
