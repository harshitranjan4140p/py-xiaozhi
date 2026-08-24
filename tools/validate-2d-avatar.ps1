$ErrorActionPreference = "Stop"
$RenRoot = Split-Path -Parent $PSScriptRoot
$AvatarRoot = Join-Path $RenRoot "src\Ren.Shell\Assets\Avatar"
$RestFrames = @(
    "idle.png",
    "blink.png",
    "talk-soft.png",
    "talk-wide.png",
    "point-left.png",
    "point-right.png"
)
$ActionFrames = @(
    "ren-fullbody-action-v1.png",
    "ren-fullbody-point-left-v1.png",
    "ren-fullbody-point-right-v1.png"
)

function Test-FrameGroup([string[]]$Frames, [string]$Label) {
    $ExpectedWidth = $null
    $ExpectedHeight = $null
    foreach ($Frame in $Frames) {
        $Path = Join-Path $AvatarRoot $Frame
        if (-not (Test-Path -LiteralPath $Path)) {
            throw "2D avatar frame is missing: $Frame"
        }
        $Bytes = [IO.File]::ReadAllBytes($Path)
        if ($Bytes.Length -lt 26 -or [Text.Encoding]::ASCII.GetString($Bytes, 1, 3) -ne "PNG") {
            throw "2D avatar frame is not a valid PNG: $Frame"
        }
        $Width = [Net.IPAddress]::NetworkToHostOrder([BitConverter]::ToInt32($Bytes, 16))
        $Height = [Net.IPAddress]::NetworkToHostOrder([BitConverter]::ToInt32($Bytes, 20))
        $ColorType = $Bytes[25]
        if ($ColorType -notin @(4, 6)) {
            throw "2D avatar frame has no alpha channel: $Frame (PNG color type $ColorType)"
        }
        if ($null -eq $ExpectedWidth) {
            $ExpectedWidth = $Width
            $ExpectedHeight = $Height
        }
        elseif ($Width -ne $ExpectedWidth -or $Height -ne $ExpectedHeight) {
            throw "2D avatar frames are misaligned: $Frame is ${Width}x${Height}, expected ${ExpectedWidth}x${ExpectedHeight}."
        }
    }
    Write-Host "$Label valid: $($Frames.Count) transparent aligned frames at ${ExpectedWidth}x${ExpectedHeight}."
}

Test-FrameGroup $RestFrames "2D rest avatar"
Test-FrameGroup $ActionFrames "2D action avatar"
