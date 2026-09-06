$ErrorActionPreference = "Stop"
$RenRoot = Split-Path -Parent $PSScriptRoot
$DataDir = if ($env:REN_DATA_DIR) {
    [IO.Path]::GetFullPath($env:REN_DATA_DIR)
} else {
    Join-Path $RenRoot "data"
}
$SecretsDir = Join-Path $DataDir "secrets"
$TelegramDir = Join-Path $DataDir "telegram"
$TokenPath = Join-Path $SecretsDir "telegram_bot_token.txt"
$PairingPath = Join-Path $TelegramDir "pairing_code.txt"
$ChatIdPath = Join-Path $TelegramDir "chat_id.txt"

Write-Host "Paste the BotFather token. It will be saved locally and will not be displayed."
$SecureToken = Read-Host "Bot token" -AsSecureString
$TokenPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureToken)
try {
    $Token = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($TokenPointer).Trim()
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($TokenPointer)
}

if ($Token -notmatch '^\d+:[A-Za-z0-9_-]{20,}$') {
    throw "That does not look like a Telegram BotFather token. Nothing was saved."
}

New-Item -ItemType Directory -Force -Path $SecretsDir, $TelegramDir | Out-Null
[IO.File]::WriteAllText($TokenPath, $Token, [Text.UTF8Encoding]::new($false))
$PairingBytes = New-Object byte[] 4
$PairingRng = [Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $PairingRng.GetBytes($PairingBytes)
} finally {
    $PairingRng.Dispose()
}
$PairingCode = -join ($PairingBytes | ForEach-Object { $_.ToString("X2") })
[IO.File]::WriteAllText($PairingPath, $PairingCode, [Text.UTF8Encoding]::new($false))
if (Test-Path -LiteralPath $ChatIdPath) {
    Remove-Item -LiteralPath $ChatIdPath -Force
}

# Restrict inherited access where NTFS ACLs are available. Failure to tighten an
# unusual filesystem is reported but does not print or delete the saved token.
try {
    & icacls.exe $SecretsDir /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" | Out-Null
    & icacls.exe $TelegramDir /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" | Out-Null
} catch {
    Write-Warning "The token was saved, but Windows could not tighten its folder ACL: $($_.Exception.Message)"
}

$Token = $null
Write-Host ""
Write-Host "Telegram token saved securely."
Write-Host "Open your bot in Telegram and send this exact message:"
Write-Host ""
Write-Host "    /start $PairingCode" -ForegroundColor Cyan
Write-Host ""
Write-Host "Ren discovers the new token automatically within about half a minute; no restart is required."
