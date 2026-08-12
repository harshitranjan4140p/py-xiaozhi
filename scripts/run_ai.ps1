param(
    [Parameter(Mandatory = $true)]
    [string]$ProjectRoot
)

$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$root = [System.IO.Path]::GetFullPath($ProjectRoot)
$python = Join-Path $root ".venv\Scripts\python.exe"
$main = Join-Path $root "main.py"
$logDir = Join-Path $env:LOCALAPPDATA "py-xiaozhi\py-xiaozhi\logs"
$stdoutLog = Join-Path $logDir "launcher-output.log"
$stderrLog = Join-Path $logDir "launcher-error.log"

function Show-LaunchError([string]$message) {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show(
        $message,
        "Ren AI could not start",
        [System.Windows.MessageBoxButton]::OK,
        [System.Windows.MessageBoxImage]::Error
    ) | Out-Null
}

try {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    Set-Content -LiteralPath $stdoutLog -Value "" -Encoding UTF8
    Set-Content -LiteralPath $stderrLog -Value "" -Encoding UTF8
    $mainArgument = '"' + $main + '"'

    $process = Start-Process `
        -FilePath $python `
        -ArgumentList @($mainArgument) `
        -WorkingDirectory $root `
        -WindowStyle Hidden `
        -RedirectStandardOutput $stdoutLog `
        -RedirectStandardError $stderrLog `
        -PassThru

    if ($process.WaitForExit(10000)) {
        $details = ""
        if (Test-Path -LiteralPath $stderrLog) {
            $details = (Get-Content -LiteralPath $stderrLog -Tail 12) -join [Environment]::NewLine
        }
        if ([string]::IsNullOrWhiteSpace($details)) {
            $details = "The process exited with code $($process.ExitCode)."
        }
        Show-LaunchError "$details`n`nFull log: $stderrLog"
        exit 1
    }
} catch {
    Show-LaunchError "$($_.Exception.Message)`n`nLauncher log folder: $logDir"
    exit 1
}
