# Скрытый запуск бота — используется планировщиком задач.
#
# Окна консоли НЕТ: его нельзя случайно закрыть (закрытие окна убивало бота), и
# оно не висит на рабочем столе. Вывод python пишется в logs\console.*.log.
# Код выхода python пробрасывается планировщику: не нулевой -> задача
# перезапустится через минуту (настройка «RestartCount» в setup_task.ps1).
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null

$out = Join-Path $logs 'console.out.log'
$err = Join-Path $logs 'console.err.log'
foreach ($f in $out, $err) {
    if ((Test-Path $f) -and (Get-Item $f).Length -gt 20MB) {
        Move-Item $f ($f -replace '\.log$', '.old.log') -Force
    }
}
"===== запуск бота " + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + " =====" | Out-File $out -Append -Encoding utf8

$py = Join-Path $root '.venv\Scripts\python.exe'
$p = Start-Process -FilePath $py -ArgumentList '-X', 'utf8', '-m', 'bot.main' `
    -WorkingDirectory $root -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $out -RedirectStandardError $err
$null = $p.Handle          # без этого ExitCode после завершения бывает пустым
$p.WaitForExit()
exit $p.ExitCode
