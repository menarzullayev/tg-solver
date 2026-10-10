# Start the tg-solver listener hidden in the background. Safe to run twice: the service
# holds a lock file and a second copy exits immediately.
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonw = (Get-Command pythonw -ErrorAction Stop).Source
$p = Start-Process -FilePath $pythonw -ArgumentList '-m', 'tgsolver.service' -WorkingDirectory $root -WindowStyle Hidden -PassThru
Set-Content -Path (Join-Path $root 'service.pid') -Value $p.Id -Encoding ascii
"tg-solver started, pid $($p.Id). Log: $HOME\.tg-solver\service.log"
