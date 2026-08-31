param([switch]$SkipTests)

$ErrorActionPreference = "Stop"
$RenRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RenRoot ".venv\Scripts\python.exe"

# Keep build/tool caches and temp files on the project drive instead of the
# possibly full system drive.
$BuildTemp = Join-Path $RenRoot ".build-tmp"
New-Item -ItemType Directory -Force -Path $BuildTemp | Out-Null
$env:TEMP = $BuildTemp
$env:TMP = $BuildTemp
$env:PIP_CACHE_DIR = Join-Path $RenRoot ".pip-cache"
$env:NUGET_PACKAGES = Join-Path $RenRoot ".nuget"
$env:NUGET_HTTP_CACHE_PATH = Join-Path $RenRoot ".nuget-http-cache"
$env:NUGET_PLUGINS_CACHE_PATH = Join-Path $RenRoot ".nuget-plugins-cache"
$env:DOTNET_CLI_HOME = Join-Path $RenRoot ".tools\dotnet-home"
$env:DOTNET_SKIP_FIRST_TIME_EXPERIENCE = "1"
$env:DOTNET_CLI_TELEMETRY_OPTOUT = "1"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    $UvPython = Join-Path $RenRoot ".tools\uv-python\cpython-3.12-windows-x86_64-none\python.exe"
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3.12 -m venv (Join-Path $RenRoot ".venv")
        if ($LASTEXITCODE -ne 0) { throw "venv creation failed (exit $LASTEXITCODE)" }
    } elseif (Test-Path -LiteralPath $UvPython) {
        & $UvPython -m venv (Join-Path $RenRoot ".venv")
        if ($LASTEXITCODE -ne 0) { throw "venv creation failed (exit $LASTEXITCODE)" }
    } elseif (Get-Command uv -ErrorAction SilentlyContinue) {
        $env:UV_CACHE_DIR = Join-Path $RenRoot ".tools\uv-cache"
        & uv venv (Join-Path $RenRoot ".venv") --python 3.12 --seed
        if ($LASTEXITCODE -ne 0) { throw "venv creation failed (exit $LASTEXITCODE)" }
    } else {
        throw "Python 3.12 not found on this machine."
    }
}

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

& $VenvPython -m pip install --disable-pip-version-check -e "$RenRoot\services\ren-core[dev]"
if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit $LASTEXITCODE)" }
& $Dotnet publish (Join-Path $RenRoot "src\Ren.Shell\Ren.Shell.csproj") -c Release -o (Join-Path $RenRoot "artifacts\app") --no-self-contained
if ($LASTEXITCODE -ne 0) { throw "dotnet publish failed (exit $LASTEXITCODE)" }

$RenData = Join-Path $RenRoot "data"
if (-not (Test-Path -LiteralPath $RenData)) {
    New-Item -ItemType Directory -Path $RenData | Out-Null
}
$Config = Join-Path $RenData "config.toml"
if (-not (Test-Path -LiteralPath $Config)) {
    Copy-Item -LiteralPath (Join-Path $RenRoot "config\ren.example.toml") -Destination $Config
}

if (-not $SkipTests) {
    & $VenvPython -m pytest (Join-Path $RenRoot "services\ren-core\tests") -q -o "cache_dir=$BuildTemp\pytest-cache"
    if ($LASTEXITCODE -ne 0) { throw "pytest failed (exit $LASTEXITCODE)" }
    & $Dotnet test (Join-Path $RenRoot "Ren.slnx") -c Release --no-restore
    if ($LASTEXITCODE -ne 0) { throw "dotnet test failed (exit $LASTEXITCODE)" }
}

Write-Host "Ren is ready. Run scripts\start-ren.ps1."
