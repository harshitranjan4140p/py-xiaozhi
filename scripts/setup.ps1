param([switch]$SkipTests)

$ErrorActionPreference = "Stop"
$RenRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RenRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    & py -3.12 -m venv (Join-Path $RenRoot ".venv")
}

& $VenvPython -m pip install --disable-pip-version-check -e "$RenRoot\services\ren-core[dev]"
& dotnet publish (Join-Path $RenRoot "src\Ren.Shell\Ren.Shell.csproj") -c Release -o (Join-Path $RenRoot "artifacts\app") --no-self-contained

$RenData = Join-Path $env:LOCALAPPDATA "Ren"
if (-not (Test-Path -LiteralPath $RenData)) {
    New-Item -ItemType Directory -Path $RenData | Out-Null
}
$Config = Join-Path $RenData "config.toml"
if (-not (Test-Path -LiteralPath $Config)) {
    Copy-Item -LiteralPath (Join-Path $RenRoot "config\ren.example.toml") -Destination $Config
}

if (-not $SkipTests) {
    & $VenvPython -m pytest (Join-Path $RenRoot "services\ren-core\tests") -q
    & dotnet test (Join-Path $RenRoot "Ren.slnx") -c Release --no-restore
}

Write-Host "Ren is ready. Run scripts\start-ren.ps1."
