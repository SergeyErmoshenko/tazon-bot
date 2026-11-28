# Память ноутбука и история падений Chrome (только чтение).
# Запуск: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\diag_mem.ps1 [-Days 7]
param([int]$Days = 7)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem

"=== Время: " + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + " ==="
"--- память ---"
"ОЗУ всего: {0:N1} ГБ; свободно: {1:N1} ГБ" -f ($os.TotalVisibleMemorySize / 1MB), ($os.FreePhysicalMemory / 1MB)
"Commit (вирт. память): лимит {0:N1} ГБ; свободно {1:N1} ГБ" -f ($os.TotalVirtualMemorySize / 1MB), ($os.FreeVirtualMemory / 1MB)
"Авто-управление файлом подкачки: " + $cs.AutomaticManagedPagefile
Get-CimInstance Win32_PageFileUsage | ForEach-Object { "pagefile {0}: выделено {1} МБ, занято {2} МБ, пик {3} МБ" -f $_.Name, $_.AllocatedBaseSize, $_.CurrentUsage, $_.PeakUsage }
if (-not (Get-CimInstance Win32_PageFileUsage)) { "pagefile: НЕТ (система без файла подкачки!)" }
$pf = Get-CimInstance Win32_PageFileSetting -ErrorAction SilentlyContinue
if ($pf) { $pf | ForEach-Object { "настройка pagefile {0}: init={1} max={2}" -f $_.Name, $_.InitialSize, $_.MaximumSize } }

"--- топ-10 по памяти сейчас (МБ, рабочее множество) ---"
Get-Process | Group-Object ProcessName | ForEach-Object {
    [pscustomobject]@{ Name = $_.Name; Count = $_.Count; MB = [math]::Round((($_.Group | Measure-Object WorkingSet64 -Sum).Sum) / 1MB) }
} | Sort-Object MB -Descending | Select-Object -First 10 | ForEach-Object { "{0,-22} x{1,-3} {2,6} МБ" -f $_.Name, $_.Count, $_.MB }

"--- питание ---"
$bat = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue
if ($bat) { "батарея: статус код={0} заряд={1}%" -f $bat.BatteryStatus, $bat.EstimatedChargeRemaining } else { "батарея: не определена" }
try {
    Get-WinEvent -FilterHashtable @{ LogName = 'System'; Id = 105; StartTime = (Get-Date).AddDays(-$Days) } -ErrorAction Stop |
        Sort-Object TimeCreated | Select-Object -Last 8 |
        ForEach-Object { "{0:MM-dd HH:mm:ss} смена источника питания: {1}" -f $_.TimeCreated, (($_.Message -replace '\s+', ' ')) }
} catch { "смен источника питания за период не зафиксировано" }

"--- падения chrome.exe (журнал Application), по дням/часам за $Days дн. ---"
$since = (Get-Date).AddDays(-$Days)
try {
    $cr = Get-WinEvent -FilterHashtable @{ LogName = 'Application'; Id = 1000; StartTime = $since } -ErrorAction Stop |
        Where-Object { $_.Message -match 'chrome\.exe' }
    "всего событий: " + @($cr).Count + "; первое: " + ($cr | Sort-Object TimeCreated | Select-Object -First 1).TimeCreated
    $cr | Group-Object { $_.TimeCreated.ToString('MM-dd HH:00') } | Sort-Object Name |
        ForEach-Object {
            $codes = ($_.Group | ForEach-Object { if ($_.Message -match 'Exception code: (0x[0-9a-f]+)') { $Matches[1] } }) -join ','
            "{0}  x{1,-2} {2}" -f $_.Name, $_.Count, $codes
        }
} catch { "событий нет: $($_.Exception.Message)" }
