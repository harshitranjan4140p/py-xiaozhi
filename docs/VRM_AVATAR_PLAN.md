# Archived Ren full-body 3D experiment

## Status

This experiment is retained for possible future use, but it is disabled and no
longer packaged or started by Ren. The production companion uses the approved
half-body 2D rig in `src/Ren.Shell/Assets/Avatar` because it has the stronger
visual match and substantially lower runtime cost.

The editable and exported deliverables are:

- `assets/3d/model/RenAvatar.blend` — editable Blender production scene.
- `artifacts/3d/RenAvatar.vrm` — portable VRM 1.0 avatar.
- `artifacts/3d/RenAvatar.runtime.glb` — optimized desktop-runtime model.
- `artifacts/3d/ren-avatar-preview-v2.png` — Blender render.
- `artifacts/3d/ren-avatar-godot-preview.png` — transparent runtime render.
- `assets/3d/reference/` — canonical portrait, turnaround, and facial rig sheet.

## Rig and avatar features

- VRM 1.0 humanoid with 54 mapped human bones and complete finger chains.
- 18 VRM preset expressions, including combined/independent blinks, five vowel
  shapes, happy, sad, angry, relaxed, and surprised.
- More than 40 underlying facial blend shapes available to the renderer.
- Six-bone custom high-ponytail chain plus the base model's hair and outfit
  secondary-bone groups. The VRM contains 28 Spring Bone 1.0 spring groups and
  12 collider groups.
- Runtime eye attention, automatic blinking, audio-amplitude lip movement, and
  procedural ponytail inertia while the avatar or window moves.
- Idle, listen, wave, point, walk, and jump clips. Non-idle clips automatically
  blend back to idle.
- MToon VRM materials. The Godot glTF runtime applies an equivalent fixed toon
  palette because a plain glTF importer does not interpret VRM MToon graphs.

## Desktop integration

`src/Ren.Avatar3D` is a deliberately small Godot compatibility-renderer window.
It is transparent, borderless, always on top, no-focus, and click-through away
from the character silhouette. It owns only the visual avatar. Ren Shell still
owns voice, policy, tools, overlays, the control center, and lifecycle.

Ren Shell sends local-only UDP commands for position, movement duration, look
target, animation, speaking state, speech level, speech bubble text, visibility,
and shutdown. The avatar returns drag position and double-click events. It also
checks that its parent Ren Shell process is alive and exits automatically if the
Shell stops. If the renderer cannot start, the existing six-frame 2D avatar is
shown automatically.

The renderer is capped at 30 FPS and uses Godot's OpenGL compatibility path,
unshaded toon materials, a 480x640 character-sized window, no shadows, and no
general-purpose cloth solver. No local AI model runs for the avatar.

## Rebuild and validation

The portable authoring tools are kept under `.tools`; nothing needs to be
installed system-wide.

```powershell
& "D:\Ren Ai\.tools\blender-5.2.0-windows-x64\blender.exe" `
  --background --python "D:\Ren Ai\tools\blender\build_ren_vroid.py"

powershell -NoProfile -ExecutionPolicy Bypass `
  -File "D:\Ren Ai\tools\validate-avatar.ps1"

dotnet publish "D:\Ren Ai\src\Ren.Shell\Ren.Shell.csproj" `
  -c Release -o "D:\Ren Ai\artifacts\app" --no-self-contained
```

`tools/validate-avatar.ps1` verifies the GLB container, VRM 1.0 extensions,
humanoid mapping, expression set, ponytail chain, and a clean Godot import.
`scripts/check.ps1` now includes this validation after the Python and .NET tests.

## Asset foundation and license

The original Ren identity, palette, added geometry, motions, reference sheets,
and runtime integration belong to this project. Production topology, skinning,
facial morphs, and hand rigging use the VRoid Studio Vita sample as a foundation.
That sample is distributed as CC0 1.0 in `madjin/vrm-samples`; its notice is
packaged at `src/Ren.Avatar3D/NOTICE.md`.
