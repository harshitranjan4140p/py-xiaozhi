$ErrorActionPreference = "Stop"
$RenRoot = Split-Path -Parent $PSScriptRoot
$VrmPath = Join-Path $RenRoot "artifacts\3d\RenAvatar.vrm"
$BlendPath = Join-Path $RenRoot "assets\3d\model\RenAvatar.blend"
$GodotPath = Join-Path $RenRoot ".tools\godot-4.7.2\Godot_v4.7.2-stable_win64_console.exe"
$GodotProject = Join-Path $RenRoot "src\Ren.Avatar3D"

foreach ($Path in @($VrmPath, $BlendPath, $GodotPath, (Join-Path $GodotProject "project.godot"))) {
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "Required avatar file is missing: $Path"
    }
}

$Bytes = [IO.File]::ReadAllBytes($VrmPath)
if ($Bytes.Length -lt 20 -or [Text.Encoding]::ASCII.GetString($Bytes, 0, 4) -ne "glTF") {
    throw "RenAvatar.vrm is not a valid GLB container."
}
$JsonLength = [BitConverter]::ToInt32($Bytes, 12)
$JsonText = [Text.Encoding]::UTF8.GetString($Bytes, 20, $JsonLength).TrimEnd(
    [char]0, [char]32, [char]9, [char]10, [char]13)
$Document = $JsonText | ConvertFrom-Json
$Extensions = @($Document.extensionsUsed)
foreach ($Required in @("VRMC_vrm", "VRMC_springBone", "VRMC_materials_mtoon")) {
    if ($Required -notin $Extensions) {
        throw "RenAvatar.vrm is missing $Required."
    }
}
if ($Document.extensions.VRMC_vrm.specVersion -ne "1.0") {
    throw "RenAvatar.vrm is not VRM 1.0."
}
$HumanBoneCount = @($Document.extensions.VRMC_vrm.humanoid.humanBones.PSObject.Properties).Count
$ExpressionNames = @($Document.extensions.VRMC_vrm.expressions.preset.PSObject.Properties.Name)
$PonytailNodes = @($Document.nodes | Where-Object { $_.name -like "Ren_Ponytail*" }).Count
if ($HumanBoneCount -lt 50 -or $PonytailNodes -lt 6) {
    throw "Avatar rig is incomplete: $HumanBoneCount humanoid bones, $PonytailNodes ponytail bones."
}
foreach ($Expression in @("aa", "ih", "ou", "ee", "oh", "blink", "happy", "sad", "surprised")) {
    if ($Expression -notin $ExpressionNames) {
        throw "Avatar expression is missing: $Expression"
    }
}

& $GodotPath --headless --editor --path $GodotProject --quit
if ($LASTEXITCODE -ne 0) {
    throw "Godot could not import the Ren avatar project."
}

Write-Host "Avatar valid: VRM 1.0, $HumanBoneCount humanoid bones, $PonytailNodes ponytail bones, $($ExpressionNames.Count) preset expressions."
