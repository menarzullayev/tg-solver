# Stop the tg-solver listener started by run.ps1.
$pidFile = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'service.pid'
if (-not (Test-Path $pidFile)) { "tg-solver is not running (no service.pid)"; exit }
$id = [int](Get-Content $pidFile)
$proc = Get-Process -Id $id -ErrorAction SilentlyContinue
if ($proc -and $proc.ProcessName -like 'python*') { Stop-Process -Id $id -Confirm:$false; "tg-solver stopped (pid $id)" }
else { "tg-solver was not running" }
Remove-Item $pidFile -Confirm:$false
