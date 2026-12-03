# Windows side of the home Paper host (workspace/plans/2026-12-03-home-host-migration.md).
# The Owner runs it once in PowerShell opened "as Administrator":
#   powershell -ExecutionPolicy Bypass -File deploy\home-host\windows-setup.ps1
# It installs the WSL distribution aiql-paper (Ubuntu 24.04, not the default), keeps
# the laptop awake on AC power with the lid closed, keeps WSL running, and starts the
# distribution at boot without anyone logging in. It reads no secret.
$ErrorActionPreference = 'Stop'
$distro = 'aiql-paper'

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw 'Open PowerShell with "Run as administrator" and run this again.' }

# 1. Power: never sleep or hibernate on AC, closing the lid does nothing on AC.
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0
powercfg /setactive SCHEME_CURRENT

# 2. WSL memory and no idle shutdown. Half the laptop's memory, at most 8 GiB.
$memGiB = [math]::Floor((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
$wslGiB = [math]::Max(4, [math]::Min(8, [math]::Floor($memGiB / 2)))
$wslconfig = Join-Path $env:USERPROFILE '.wslconfig'
@"
[wsl2]
memory=${wslGiB}GB
swap=4GB
vmIdleTimeout=-1
"@ | Set-Content -Encoding ascii $wslconfig
Write-Host "Laptop memory ${memGiB} GiB; WSL gets ${wslGiB} GiB."
if ($memGiB -lt 8) { Write-Warning 'Less than 8 GiB of memory: the bots and builds will be tight.' }

# 3. The distribution, named aiql-paper, never the default.
wsl --update
$existing = (wsl --list --quiet) -replace "`0", '' | Where-Object { $_ -ne '' }
if ($existing -notcontains $distro) {
    wsl --install Ubuntu-24.04 --name $distro --no-launch
}
$others = $existing | Where-Object { $_ -ne $distro }
if ($others) { wsl --set-default ($others | Select-Object -First 1) }

# 4. Start it at boot, before anyone logs in, and keep it running.
$action = New-ScheduledTaskAction -Execute 'wsl.exe' -Argument "-d $distro --exec /bin/sh -c 'exec sleep infinity'"
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0 -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
# S4U: runs at boot without anyone logging in and without storing a Windows password.
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
Register-ScheduledTask -TaskName 'aiql-paper keep running' -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Force | Out-Null

Write-Host ''
Write-Host "Next: run 'wsl -d $distro' once, create your Linux user and password when asked,"
Write-Host 'then follow the Linux steps in docs/operations/paper-host.md (家用主機).'
Write-Host 'Also set Windows Update active hours to 07:00-05:00 in Settings > Windows Update > Advanced options.'
