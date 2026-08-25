"""Prepare Ren's one-source continuously deformable mouth.

The runtime never swaps mouth artwork. It renders this one painted mouth twice,
clips it into upper/lower lips, and separates those halves over a shaded cavity.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw


MOUTH_CENTER = (497.0, 609.0)
MOUTH_BOX = (459, 582, 535, 636)


def smoothstep(edge0: float, edge1: float, value: np.ndarray) -> np.ndarray:
    value = np.clip((value - edge0) / (edge1 - edge0), 0.0, 1.0)
    return value * value * (3.0 - 2.0 * value)


def remove_original_mouth(source: Image.Image) -> Image.Image:
    pixels = np.asarray(source.convert("RGBA"), dtype=np.uint8)
    center_x, center_y = MOUTH_CENTER
    radius_x, radius_y = 38.0, 18.0
    yy, xx = np.mgrid[0 : pixels.shape[0], 0 : pixels.shape[1]]
    distance = np.sqrt(
        ((xx - center_x) / radius_x) ** 2 + ((yy - center_y) / radius_y) ** 2
    )
    # Cover the complete canonical smile. The old mask was centred seven pixels
    # too far right and left the dark left corner visible below the moving lips.
    hard_mask = (distance <= 1.02).astype(np.uint8) * 255
    inpainted = cv2.inpaint(pixels[..., :3], hard_mask, 5.0, cv2.INPAINT_TELEA)
    blend = 1.0 - smoothstep(0.88, 1.12, distance)
    result = pixels.copy().astype(np.float32)
    result[..., :3] = (
        result[..., :3] * (1.0 - blend[..., None])
        + inpainted.astype(np.float32) * blend[..., None]
    )
    return Image.fromarray(np.clip(result, 0, 255).astype(np.uint8), "RGBA")


def extract_neutral(source: Image.Image, base: Image.Image) -> Image.Image:
    """Extract the approved portrait's own lip paint over transparency.

    The previous build imported a large glossy mouth from a separate viseme
    sheet. It did not match the canonical face and was then scaled and centred
    differently. Here the only moving pixels are pigments recovered from the
    exact production portrait.
    """

    source_pixels = np.asarray(source.convert("RGBA"), dtype=np.uint8)
    base_pixels = np.asarray(base.convert("RGBA"), dtype=np.uint8)
    left, top, right, bottom = MOUTH_BOX
    source_crop = source_pixels[top:bottom, left:right].copy()
    base_crop = base_pixels[top:bottom, left:right]
    difference = np.max(
        np.abs(source_crop[..., :3].astype(np.int16) - base_crop[..., :3].astype(np.int16)),
        axis=2,
    )

    height, width = difference.shape
    yy, xx = np.mgrid[0:height, 0:width]
    feature_zone = ((xx - width / 2) / 35.0) ** 2 + ((yy - height / 2) / 14.5) ** 2 <= 1.0
    feature_mask = (difference >= 16) & feature_zone

    # Keep small anti-aliased highlight components but discard isolated skin
    # texture differences created by inpainting.
    component_count, labels, stats, _ = cv2.connectedComponentsWithStats(
        feature_mask.astype(np.uint8), connectivity=8
    )
    retained = np.zeros_like(feature_mask, dtype=np.uint8)
    for label in range(1, component_count):
        if stats[label, cv2.CC_STAT_AREA] >= 2:
            retained[labels == label] = 255
    alpha = cv2.GaussianBlur(retained, (3, 3), 0.45)
    alpha[alpha < 18] = 0
    source_crop[..., 3] = alpha
    return Image.fromarray(source_crop, "RGBA")


def render_preview(base: Image.Image, mouth: Image.Image, output: Path) -> None:
    preview = base.copy()
    preview.alpha_composite(mouth, MOUTH_BOX[:2])
    output.parent.mkdir(parents=True, exist_ok=True)
    preview.save(output)


def render_open_preview(base: Image.Image, mouth: Image.Image, output: Path) -> None:
    """Approximate the runtime's AH deformation for quick authoring QA."""
    box_width, box_height = 76, 54
    layer = Image.new("RGBA", (box_width, box_height), (0, 0, 0, 0))
    layer.alpha_composite(mouth, (0, 0))
    split_y = box_height // 2
    upper = layer.crop((0, 0, box_width, split_y))
    lower = layer.crop((0, split_y, box_width, box_height))
    deformed = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    ImageDraw.Draw(deformed).ellipse((13, 17, 63, 39), fill=(50, 21, 31, 244))
    deformed.alpha_composite(upper, (0, -3))
    deformed.alpha_composite(lower, (0, split_y + 6))
    preview = base.copy()
    preview.alpha_composite(deformed, MOUTH_BOX[:2])
    output.parent.mkdir(parents=True, exist_ok=True)
    preview.save(output)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--master", type=Path, required=True)
    parser.add_argument("--sheet", type=Path, help="Deprecated authoring reference; ignored")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--preview", type=Path)
    parser.add_argument("--open-preview", type=Path)
    args = parser.parse_args()

    master = Image.open(args.master)
    if master.size != (1024, 1536):
        raise ValueError(f"Expected a 1024x1536 master, received {master.size}")
    args.out.mkdir(parents=True, exist_ok=True)
    base = remove_original_mouth(master)
    mouth = extract_neutral(master, base)
    base.save(args.out / "base-mouthless.png")
    mouth.save(args.out / "mouth-neutral.png")
    if args.preview:
        render_preview(base, mouth, args.preview)
    if args.open_preview:
        render_open_preview(base, mouth, args.open_preview)
    print(f"Wrote intact portrait and one deformable mouth to {args.out}")


if __name__ == "__main__":
    main()
