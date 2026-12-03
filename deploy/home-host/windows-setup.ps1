# Windows side of the home Paper host (workspace/plans/2026-12-03-home-host-migration.md).
# The Owner's laptop has no administrator rights, so everything here runs as the
# Owner's own account, in a normal PowerShell window:
#   powershell -ExecutionPolicy Bypass -File deploy\home-host\windows-setup.ps1
# It installs the WSL distribution aiql-paper (Ubuntu 24.04, not the default), keeps
# the laptop awake on AC power with the lid closed, keeps WSL running, and wakes the
# distribution when the Owner logs in to Windows. Without administrator rights a task
# cannot run before a login: after a restart the bots stay down until the Owner logs in.
# It reads no secret.
$ErrorActionPreference = 'Stop'
$distro = 'aiql-paper'

# 1. Power: never sleep or hibernate on AC, closing the lid does nothing on AC.
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0
powercfg /setactive SCHEME_CURRENT

# 2. WSL memory (one VM shared by every distribution) and no idle shutdown.
$wslconfig = Join-Path $env:USERPROFILE '.wslconfig'
if (Test-Path $wslconfig) {
    Write-Warning "$wslconfig exists; not overwritten. It needs [wsl2] memory=12GB, swap=4GB, vmIdleTimeout=-1."
} else {
    "[wsl2]`nmemory=12GB`nswap=4GB`nvmIdleTimeout=-1" | Set-Content -Encoding ascii $wslconfig
}

# 3. The distribution, named aiql-paper, never the default.
$existing = (wsl --list --quiet) -replace "`0", '' | Where-Object { $_ -ne '' }
if ($existing -notcontains $distro) {
    wsl --install Ubuntu-24.04 --name $distro --no-launch
}

# 4. Wake it at the Owner's logon and keep it running, in a hidden window.
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -Command wsl.exe -d $distro --exec sleep infinity"
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0 -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName 'aiql-paper keep running' -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null

Write-Host ''
Write-Host "Next: run 'wsl -d $distro' once, create your Linux user and password when asked,"
Write-Host 'then follow the Linux steps in docs/operations/paper-host.md (家用主機).'
