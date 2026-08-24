$ErrorActionPreference = "Stop"
$RenRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RenRoot ".venv\Scripts\python.exe"

& $VenvPython -m compileall -q (Join-Path $RenRoot "services\ren-core\src")
& $VenvPython -m pytest (Join-Path $RenRoot "services\ren-core\tests") -q
& dotnet build (Join-Path $RenRoot "Ren.slnx") -c Release
& dotnet test (Join-Path $RenRoot "Ren.slnx") -c Release --no-build
& (Join-Path $RenRoot "tools\validate-2d-avatar.ps1")
