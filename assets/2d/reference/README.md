# Ren 2D character sources

- `ren-halfbody-final-concept.png` is the user-approved final portrait and the
  visual identity reference.
- `ren-halfbody-final-green.png` is the one-time clean chroma authoring image.
  The alpha-removal pass produced the shipped
  `src/Ren.Shell/Assets/AvatarHalfBody/ren-halfbody-master.png`.
- `ren-halfbody-final-chroma.png` is an earlier authoring experiment retained
  for provenance; it is not packaged.
- `ren-final-canonical.png`, `ren-final-rig-master-white.png`, and
  `ren-cute-turnaround-v1.png` document the retired full-body experiment and are
  not used by the current application.

The production half-body exporter keeps the approved face/body pixels together
and separates only outer hair. See `tools/avatar/README.md` for regeneration and
validation commands.
