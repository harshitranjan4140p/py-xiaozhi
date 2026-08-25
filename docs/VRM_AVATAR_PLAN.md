# Ren avatar renderer decision

## Status

Ren currently ships the approved fixed half-body 2D portrait because it has the
strongest identity match and the lowest runtime cost. The face and torso are one
seamless base; only outer hair is spring-deformed. Gaze, blink, speech, brow,
cheek, and emotion overlays run locally. Locomotion and ragdoll behavior were
removed by design.

The 3D renderer is an archived optional foundation for a future locomotion mode:
side/back turns, planted feet, reusable humanoid clips, and continuous full-body
motion. It remains disabled because the prototype VRM does not meet the visual
quality of the approved Ren artwork. Do not enable it merely to gain motion;
replace and approve the model first.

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

## Desktop integration target

`src/Ren.Avatar3D` is a deliberately small Godot compatibility-renderer window.
It is transparent, borderless, always on top, no-focus, and click-through away
from the character silhouette. It owns only the visual avatar. Ren Shell still
owns voice, policy, tools, overlays, the control center, and lifecycle.

The compatibility renderer already accepts local-only UDP commands for position,
movement duration, look target, animation, speaking state, speech level, speech
bubble text, visibility, and shutdown. Before production activation, Ren Shell
still needs a renderer feature flag and lifecycle bridge. The 2D avatar must
remain the automatic fallback if the renderer or model cannot start.

The renderer is capped at 30 FPS and uses Godot's OpenGL compatibility path,
unshaded toon materials, a 480x640 character-sized window, no shadows, and no
general-purpose cloth solver. No local AI model runs for the avatar.

## Production activation gates

- An approved VRM matches the canonical face, skin tone, proportions, hair, and
  outfit from `assets/2d/reference/ren-final-canonical.png`.
- Front, profile, and three-quarter review renders pass before integration.
- Idle, talk, walk, turn, jump, land, point, wave, grabbed, and emotional clips
  blend without foot sliding or joint pops.
- Hair and outfit spring bones stay stable at 30 FPS on the target PC.
- The transparent Windows overlay passes two-monitor movement, screen capture,
  click-through, focus, hide/return, and crash-fallback tests.
- The shipped default remains 2D until the 3D model clears every gate above.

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
