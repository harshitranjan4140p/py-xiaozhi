param([switch]$Quiet)

$ErrorActionPreference = "Stop"
$RenRoot = Split-Path -Parent $PSScriptRoot
$RenExe = Join-Path $RenRoot "artifacts\app\Ren.Shell.exe"

function Get-SmartAppControlState {
    try {
        $Policy = Get-ItemProperty -LiteralPath "HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy" -ErrorAction Stop
        return [int]$Policy.VerifiedAndReputablePolicyState
    } catch {
        return -1
    }
}

function Assert-RenCanExecute([string]$Path) {
    if ((Get-SmartAppControlState) -ne 1) { return }
    $Signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($Signature.Status -eq "Valid") { return }
    throw @"
Windows Smart App Control is ON and blocked Ren because this locally built file is not signed by a trusted code-signing provider:
$Path

This policy also blocks unsigned native Python extensions used by Ren, so changing Start-Process or using dotnet.exe cannot bypass it.

Supported choices:
1. Sign every Ren executable and native dependency with a certificate from a provider trusted by Microsoft.
2. If this is your development PC, open Windows Security > App & browser control > Smart App Control settings and turn Smart App Control Off.

Turning Smart App Control Off is a Windows security decision and Microsoft says it cannot be turned back On without resetting or reinstalling Windows. Ren will not change it automatically.
See docs\SMART_APP_CONTROL.md for the verified diagnosis.
"@
}

if (-not (Test-Path -LiteralPath $RenExe)) {
    & (Join-Path $PSScriptRoot "setup.ps1") -SkipTests
    if ($LASTEXITCODE -ne 0) { throw "setup failed (exit $LASTEXITCODE)" }
}

Assert-RenCanExecute $RenExe
$env:REN_OPEN_SETUP = if ($Quiet) { "0" } else { "1" }
try {
    Start-Process -FilePath $RenExe -WorkingDirectory $RenRoot
} catch [System.InvalidOperationException] {
    if ($_.Exception.Message -like "*Application Control policy has blocked*") {
        throw "Windows Application Control blocked Ren.Shell.exe. See docs\SMART_APP_CONTROL.md. Original error: $($_.Exception.Message)"
    }
    throw
}
