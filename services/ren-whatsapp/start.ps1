$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$environmentFile = Join-Path $root ".runtime.env"

if (-not (Test-Path -LiteralPath $environmentFile)) {
    $bytes = [byte[]]::new(32)
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($bytes) } finally { $generator.Dispose() }
    $token = ([BitConverter]::ToString($bytes) -replace '-', '').ToLowerInvariant()
    [IO.File]::WriteAllText($environmentFile, "REN_CONNECTOR_TOKEN=$token`n")
}

$line = Get-Content -LiteralPath $environmentFile | Where-Object { $_ -like "REN_CONNECTOR_TOKEN=*" } | Select-Object -First 1
if (-not $line) { throw "Missing REN_CONNECTOR_TOKEN in $environmentFile" }
$token = $line.Substring("REN_CONNECTOR_TOKEN=".Length)

docker compose --project-directory $root --env-file $environmentFile up -d --build
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed (exit $LASTEXITCODE)" }
$configured = $false
try {
    $payload = @{
        base_url = "http://127.0.0.1:8771"
        token = $token
        enabled = $true
        poll_seconds = 3
    } | ConvertTo-Json
    Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/v1/integrations/whatsapp" -Method Put -ContentType "application/json" -Body $payload | Out-Null
    $configured = $true
} catch {
    Write-Warning "The sidecar started, but Ren Core was unavailable. Start Ren, then run this script again to configure it automatically."
}
Write-Output "REN_CONFIGURED=$($configured.ToString().ToLowerInvariant())"
Write-Output "PAIRING_URL=http://127.0.0.1:8771/pair"
