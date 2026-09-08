$ErrorActionPreference = "Stop"
$RenRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RenRoot ".venv\Scripts\python.exe"

# Keep build/tool caches and temp files on the project drive instead of the
# possibly full system drive.
$BuildTemp = Join-Path $RenRoot ".build-tmp"
New-Item -ItemType Directory -Force -Path $BuildTemp | Out-Null
$env:TEMP = $BuildTemp
$env:TMP = $BuildTemp
$env:NUGET_PACKAGES = Join-Path $RenRoot ".nuget"
$env:NUGET_HTTP_CACHE_PATH = Join-Path $RenRoot ".nuget-http-cache"
$env:NUGET_PLUGINS_CACHE_PATH = Join-Path $RenRoot ".nuget-plugins-cache"
$env:DOTNET_CLI_HOME = Join-Path $RenRoot ".tools\dotnet-home"
$env:DOTNET_SKIP_FIRST_TIME_EXPERIENCE = "1"
$env:DOTNET_CLI_TELEMETRY_OPTOUT = "1"

$LocalDotnetDir = Join-Path $RenRoot ".tools\dotnet"
$LocalDotnet = Join-Path $LocalDotnetDir "dotnet.exe"
if (Test-Path -LiteralPath $LocalDotnet) {
    $Dotnet = $LocalDotnet
    $env:DOTNET_ROOT = $LocalDotnetDir
    $env:PATH = "$LocalDotnetDir;$env:PATH"
} else {
    $Dotnet = (Get-Command dotnet -ErrorAction SilentlyContinue).Source
    if (-not $Dotnet) { throw "dotnet not found on PATH or in .tools\dotnet" }
}

$GitCmd = Join-Path $RenRoot ".tools\git\cmd"
if (Test-Path -LiteralPath $GitCmd) { $env:PATH = "$GitCmd;$env:PATH" }
$PytestCache = Join-Path $BuildTemp "pytest-cache"
$PytestBaseTemp = Join-Path $BuildTemp "pytest-$PID"

# Role introductions must always stay under 1500 tokens
# (conservative estimate: 4 characters per token).
Get-ChildItem (Join-Path $RenRoot "config\personas") -Filter "*.md" | ForEach-Object {
    $PersonaText = Get-Content -LiteralPath $_.FullName -Raw
    $PersonaTokens = [math]::Ceiling($PersonaText.Length / 4)
    if ($PersonaTokens -ge 1500) {
        throw "$($_.Name) role introduction is about $PersonaTokens tokens; the limit is 1500"
    }
}

& $VenvPython -m compileall -q (Join-Path $RenRoot "services\ren-core\src")
if ($LASTEXITCODE -ne 0) { throw "compileall failed (exit $LASTEXITCODE)" }
& $VenvPython -m pytest (Join-Path $RenRoot "services\ren-core\tests") -q --basetemp $PytestBaseTemp -o "cache_dir=$PytestCache"
if ($LASTEXITCODE -ne 0) { throw "pytest failed (exit $LASTEXITCODE)" }
& $Dotnet build (Join-Path $RenRoot "Ren.slnx") -c Release
if ($LASTEXITCODE -ne 0) { throw "dotnet build failed (exit $LASTEXITCODE)" }
& $Dotnet test (Join-Path $RenRoot "Ren.slnx") -c Release --no-build
if ($LASTEXITCODE -ne 0) { throw "dotnet test failed (exit $LASTEXITCODE)" }
& (Join-Path $RenRoot "tools\validate-2d-avatar.ps1")
if ($LASTEXITCODE -ne 0) { throw "avatar validation failed (exit $LASTEXITCODE)" }
