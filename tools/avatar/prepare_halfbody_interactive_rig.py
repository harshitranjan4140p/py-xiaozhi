#!/usr/bin/env python3
"""Prepare Ren's fixed half-body runtime layers from the approved alpha master.

The production window deliberately does not treat the avatar like a ragdoll.
Only outer hair that is already drawn over transparent background is separated;
the face, shoulders and inner hair remain a single seamless master. This makes
interactive hair pulls possible without revealing unpainted holes.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image


def crop_rgba(rgba: np.ndarray) -> tuple[Image.Image, list[int]]:
    ys, xs = np.where(rgba[..., 3] > 4)
    if len(xs) == 0:
        raise ValueError("layer is empty")
    bounds = [int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1)]
    left, top, right, bottom = bounds
    return Image.fromarray(rgba[top:bottom, left:right], "RGBA"), bounds


def masked_layer(source: np.ndarray, mask: np.ndarray) -> np.ndarray:
    layer = np.zeros_like(source)
    layer[mask] = source[mask]
    return layer


def save_layer(
    name: str,
    rgba: np.ndarray,
    out: Path,
    parts: dict[str, dict[str, object]],
) -> None:
    image, bounds = crop_rgba(rgba)
    destination = out / f"{name}.png"
    image.save(destination, optimize=True)
    parts[name] = {"file": destination.name, "bbox": bounds}


def dominant_skin_color(source: np.ndarray) -> str:
    # Central cheek samples avoid eyes, hair, earrings and clothing.
    samples = np.concatenate(
        [
            source[525:600, 365:410, :3].reshape(-1, 3),
            source[515:590, 605:650, :3].reshape(-1, 3),
            source[560:635, 455:565, :3].reshape(-1, 3),
        ]
    )
    plausible = samples[
        (samples[:, 0] > 115)
        & (samples[:, 0] > samples[:, 1])
        & (samples[:, 1] > samples[:, 2] * 0.72)
    ]
    rgb = np.median(plausible if len(plausible) else samples, axis=0).astype(np.uint8)
    return "#" + "".join(f"{value:02X}" for value in rgb)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()

    master_image = Image.open(args.source).convert("RGBA")
    source = np.asarray(master_image).copy()
    height, width = source.shape[:2]
    if (width, height) != (1024, 1536):
        raise ValueError(f"expected 1024x1536 master, got {width}x{height}")

    yy, xx = np.mgrid[:height, :width]
    rgb = source[..., :3]
    alpha = source[..., 3]
    # Hair is neutral/dark blue-black. The strict blue ceiling keeps indigo
    # sleeves out of the interactive masks.
    hair = (
        (alpha > 8)
        & (rgb[..., 0] < 82)
        & (rgb[..., 1] < 88)
        & (rgb[..., 2] < 112)
        & ((rgb[..., 0].astype(np.int16) + rgb[..., 1] + rgb[..., 2]) < 235)
    )

    ponytail = hair & (yy < 345) & (xx > 360) & (xx < 720)
    left_outer = hair & (xx < 315) & (yy > 430)
    right_outer = hair & (xx > 705) & (yy > 410)
    # The masks are disjoint, which makes the base + layers reconstruct the
    # approved master pixel-for-pixel at the neutral pose.
    ponytail &= ~(left_outer | right_outer)
    movable = ponytail | left_outer | right_outer

    base = source.copy()
    base[movable] = 0
    args.out.mkdir(parents=True, exist_ok=True)
    Image.fromarray(base, "RGBA").save(args.out / "base.png", optimize=True)

    parts: dict[str, dict[str, object]] = {
        "base": {"file": "base.png", "bbox": [0, 0, width, height]}
    }
    save_layer("hair-left", masked_layer(source, left_outer), args.out, parts)
    save_layer("hair-right", masked_layer(source, right_outer), args.out, parts)
    save_layer("hair-ponytail", masked_layer(source, ponytail), args.out, parts)

    # Preserve the exact blue irises as tiny overlays. WPF clips them inside
    # rebuilt sclera masks so gaze motion never spills outside the eye.
    blue = (
        (alpha > 24)
        & (rgb[..., 2] > 105)
        & (rgb[..., 2] > rgb[..., 0] * 1.22)
        & (rgb[..., 2] > rgb[..., 1] * 1.08)
    )
    viewer_left_eye = blue & (xx > 380) & (xx < 485) & (yy > 470) & (yy < 555)
    viewer_right_eye = blue & (xx > 525) & (xx < 625) & (yy > 465) & (yy < 550)
    save_layer("iris-viewer-left", masked_layer(source, viewer_left_eye), args.out, parts)
    save_layer("iris-viewer-right", masked_layer(source, viewer_right_eye), args.out, parts)

    manifest = {
        "version": 1,
        "canvas": {"width": width, "height": height},
        "source": args.source.name,
        "renderer": "native-wpf-fixed-halfbody",
        "parts": parts,
        "anchors": {
            "eye_viewer_left": [431, 514],
            "eye_viewer_right": [570, 507],
            "mouth": [504, 610],
            "head": [510, 455],
            "hair_left_pull": [190, 930],
            "hair_right_pull": [835, 930],
            "ponytail_pull": [535, 205],
        },
        "colors": {"skin": dominant_skin_color(source)},
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if args.preview:
        preview = Image.fromarray(base, "RGBA")
        for name in ("hair-left", "hair-right", "hair-ponytail"):
            entry = parts[name]
            part = Image.open(args.out / str(entry["file"])).convert("RGBA")
            left, top, _, _ = entry["bbox"]
            preview.alpha_composite(part, (left, top))
        args.preview.parent.mkdir(parents=True, exist_ok=True)
        preview.save(args.preview, optimize=True)

    print(f"Wrote {len(parts)} fixed half-body layers to {args.out}")
    print(f"Skin color: {manifest['colors']['skin']}")
    print(f"Manifest: {args.manifest}")


if __name__ == "__main__":
    main()
