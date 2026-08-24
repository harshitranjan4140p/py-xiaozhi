param([switch]$Quiet)

$ErrorActionPreference = "Stop"
$RenRoot = Split-Path -Parent $PSScriptRoot
$RenExe = Join-Path $RenRoot "artifacts\app\Ren.Shell.exe"

if (-not (Test-Path -LiteralPath $RenExe)) {
    & (Join-Path $PSScriptRoot "setup.ps1") -SkipTests
}

$env:REN_OPEN_SETUP = if ($Quiet) { "0" } else { "1" }
Start-Process -FilePath $RenExe -WorkingDirectory $RenRoot
