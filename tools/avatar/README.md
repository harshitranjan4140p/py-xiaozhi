# Ren half-body avatar authoring

Ren does not run an image model locally. The approved character is prepared once,
then the Windows shell loads ordinary transparent PNG resources.

The production runtime keeps the face, eyes, hair, clothes, shoulders, and torso
as one intact texture. The canonical portrait's own lip pixels are recovered as
one transparent layer, rendered as upper and lower halves, and continuously
deformed around a shaded cavity. No alternate mouth image is swapped in. This
preserves the approved face and avoids seams from moving portrait cutouts.

Regenerate the production mouth resources with:

```powershell
uv run --with-requirements tools/avatar/requirements.txt `
  python tools/avatar/prepare_deformable_mouth.py `
  --master src/Ren.Shell/Assets/AvatarHalfBody/ren-halfbody-master.png `
  --out src/Ren.Shell/Assets/AvatarHalfBody/Mouth `
  --preview assets/2d/authoring/ren-mouth-neutral-preview.png `
  --open-preview assets/2d/authoring/ren-mouth-open-preview.png
```

`prepare_halfbody_interactive_rig.py`, `prepare_layered_rig.py`, and the old
multi-viseme mouth experiment remain archived authoring references and are not
packaged by Ren Shell. Validate production assets with
`tools/validate-2d-avatar.ps1` and visually inspect the neutral preview before
publishing.
