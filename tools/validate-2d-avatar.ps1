$ErrorActionPreference = "Stop"
$RenRoot = Split-Path -Parent $PSScriptRoot
$AvatarRoot = Join-Path $RenRoot "src\Ren.Shell\Assets\AvatarHalfBody"
$MouthRoot = Join-Path $AvatarRoot "Mouth"
$ManifestPath = Join-Path $AvatarRoot "rig-manifest.json"

if (-not (Test-Path -LiteralPath $ManifestPath)) {
    throw "Half-body avatar manifest is missing: $ManifestPath"
}

$Manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
if ($Manifest.renderer -ne "native-wpf-connected-deformation-mesh") {
    throw "Unexpected avatar renderer: $($Manifest.renderer)"
}
if ($Manifest.source -ne "ren-halfbody-master.png") {
    throw "Unexpected avatar source: $($Manifest.source)"
}
if ($Manifest.runtime_guarantees.moving_portrait_cutouts -ne $false) {
    throw "The runtime avatar must not use moving portrait cutouts."
}
if ($Manifest.runtime_guarantees.connected_portrait_mesh -ne $true) {
    throw "The intact portrait deformation mesh is not enabled."
}
if ($Manifest.runtime_guarantees.cursor_eye_uv_warp -ne $true) {
    throw "Seam-safe cursor eye tracking is not enabled."
}
if ($Manifest.runtime_guarantees.intentional_gaze_hold -ne $true -or
    $Manifest.runtime_guarantees.frame_synchronized_motion -ne $true) {
    throw "Frame-synchronized gaze with intentional target holds is not enabled."
}
if ($Manifest.runtime_guarantees.procedural_blinking -ne $true -or
    $Manifest.runtime_guarantees.expression_brow_deformation -ne $true) {
    throw "The connected portrait facial deformation rig is incomplete."
}
if ($Manifest.runtime_guarantees.left_to_right_wind_field -ne $true -or
    $Manifest.runtime_guarantees.spring_damped_gusts -ne $true) {
    throw "Spring-damped left-to-right wind is not enabled."
}
if ($Manifest.runtime_guarantees.independent_secondary_springs.Count -lt 4) {
    throw "Independent hair and accessory spring groups are missing."
}
if ($Manifest.runtime_guarantees.alternate_mouth_artwork -ne $false) {
    throw "The runtime avatar must not swap alternate mouth artwork."
}
if ($Manifest.runtime_guarantees.continuous_pcm_deformation -ne $true) {
    throw "Continuous PCM mouth deformation is not enabled."
}
if ($Manifest.runtime_guarantees.continuous_viseme_blending -ne $true) {
    throw "Continuous viseme coarticulation is not enabled."
}

$DecodedPixels = 0L
$PartCount = 0
foreach ($Part in $Manifest.parts.PSObject.Properties) {
    $PartCount++
    $Value = $Part.Value
    $Path = Join-Path $MouthRoot $Value.file
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "Avatar texture is missing: $($Value.file)"
    }
    $Bytes = [IO.File]::ReadAllBytes($Path)
    if ($Bytes.Length -lt 26 -or [Text.Encoding]::ASCII.GetString($Bytes, 1, 3) -ne "PNG") {
        throw "Avatar texture is not a valid PNG: $($Value.file)"
    }
    $Width = [Net.IPAddress]::NetworkToHostOrder([BitConverter]::ToInt32($Bytes, 16))
    $Height = [Net.IPAddress]::NetworkToHostOrder([BitConverter]::ToInt32($Bytes, 20))
    $ColorType = $Bytes[25]
    if ($ColorType -notin @(4, 6)) {
        throw "Avatar texture has no alpha channel: $($Value.file)"
    }
    if ($Width -ne $Value.width -or $Height -ne $Value.height) {
        throw "Avatar texture $($Value.file) is ${Width}x${Height}; expected $($Value.width)x$($Value.height)."
    }
    $DecodedPixels += [long]$Width * $Height
}

if ($PartCount -ne 2) {
    throw "Expected one intact portrait and one deformable mouth texture, found $PartCount."
}
if ($DecodedPixels -ge 3000000) {
    throw "Half-body texture budget exceeded: $DecodedPixels decoded pixels."
}

$Project = Get-Content -LiteralPath (Join-Path $RenRoot "src\Ren.Shell\Ren.Shell.csproj") -Raw
if ($Project -match 'AvatarHalfBody\\Rig\\\*\.png') {
    throw "Legacy clipped rig textures are still packaged by Ren.Shell."
}

Write-Host "Half-body avatar valid: one intact portrait, one continuously deformable alpha mouth, $DecodedPixels decoded pixels."
