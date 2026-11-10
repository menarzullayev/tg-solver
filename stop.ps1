# Stop the tg-solver listener, however it was started (run.ps1 or the scheduled task).
# Stop-Process ends it without letting it log anything, so the stop is written down first
# (~/.tg-solver/stop.request); the next start then reports "stopped by stop.ps1" instead of
# "ended without stopping" (tgsolver/lifecycle.py).
$procs = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -like '*tgsolver.service*' }
if (-not $procs) { "tg-solver is not running"; exit }
$data = Join-Path $HOME '.tg-solver'
foreach ($p in $procs) {
    $request = @{ pid = [int]$p.ProcessId; at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds(); by = 'stop.ps1' } | ConvertTo-Json -Compress
    Set-Content -Path (Join-Path $data 'stop.request') -Value $request -Encoding utf8
    Stop-Process -Id $p.ProcessId -Confirm:$false; "tg-solver stopped (pid $($p.ProcessId))"
}
$pidFile = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'service.pid'
if (Test-Path $pidFile) { Remove-Item $pidFile -Confirm:$false }
