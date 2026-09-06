param([switch]$Remove)

$ErrorActionPreference = "Stop"
$RenRoot = Split-Path -Parent $PSScriptRoot
$RenExe = Join-Path $RenRoot "artifacts\app\Ren.Shell.exe"
$TaskName = "Ren AI Companion"

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Ren auto-start was removed."
    exit 0
}

if (-not (Test-Path -LiteralPath $RenExe)) {
    & (Join-Path $PSScriptRoot "setup.ps1") -SkipTests
    if ($LASTEXITCODE -ne 0) { throw "setup failed (exit $LASTEXITCODE)" }
}

$Action = New-ScheduledTaskAction -Execute $RenExe -WorkingDirectory $RenRoot
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$Principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $TaskName `
    -Description "Keeps Ren AI and its background Core running for the signed-in user." `
    -Action $Action `
    -Trigger $Trigger `
    -Principal $Principal `
    -Settings $Settings `
    -Force | Out-Null

Write-Host "Ren will now start at sign-in and Windows will restart it after an unexpected exit."
Write-Host "It stays quiet in the tray when the avatar is hidden. Run this script with -Remove to uninstall."
