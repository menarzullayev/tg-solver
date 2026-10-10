# Stop the tg-solver listener, however it was started (run.ps1 or the scheduled task).
$procs = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -like '*tgsolver.service*' }
if (-not $procs) { "tg-solver is not running"; exit }
foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Confirm:$false; "tg-solver stopped (pid $($p.ProcessId))" }
$pidFile = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'service.pid'
if (Test-Path $pidFile) { Remove-Item $pidFile -Confirm:$false }
