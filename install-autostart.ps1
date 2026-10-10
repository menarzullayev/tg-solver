# Register a Task Scheduler entry that starts tg-solver at logon (hidden, no console window).
# Re-running replaces the task. Remove with: Unregister-ScheduledTask -TaskName tg-solver
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonw = (Get-Command pythonw -ErrorAction Stop).Source
$action = New-ScheduledTaskAction -Execute $pythonw -Argument '-m tgsolver.service' -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'tg-solver' -Action $action -Trigger $trigger -Settings $settings `
    -Description 'Telegram group listener (D:\Linux\Projects\tg-solver)' -Force | Out-Null
"tg-solver autostart registered (runs at logon as $env:USERNAME)"
