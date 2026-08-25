#!/usr/bin/env python3
"""Turn a See-through PSD into Ren's deterministic full-body layer pack.

This is an authoring-time utility.  It is deliberately not part of Ren's
runtime: the cloud/AI decomposition is performed once, and the desktop
companion loads only ordinary PNG resources afterwards.

The utility preserves the high-resolution visible pixels from the approved
rig-master image while retaining See-through's inpainted pixels underneath
occluding parts.  That distinction is what prevents seams when hair, eyes,
arms, or clothing move independently.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image
from psd_tools import PSDImage


# Bottom-to-top order used by the WPF compositor.  See-through occasionally
# writes facial layers in an order that hides the irises beneath the sclera;
# semantic ordering here makes the result deterministic.
DRAW_ORDER = [
    "back-hair",
    "neck",
    "legwear-r",
    "legwear-l",
    "footwear-r",
    "footwear-l",
    "bottomwear",
    "topwear",
    "handwear-r",
    "handwear-l",
    "ears-r",
    "ears-l",
    "face",
    "earwear",
    "eyewhite-r",
    "eyewhite-l",
    "irides-r",
    "irides-l",
    "eyelash-r",
    "eyelash-l",
    "eyebrow-r",
    "eyebrow-l",
    "nose",
    "mouth",
    "front-hair",
    "headwear",
]


def slug(value: str) -> str:
    normalized = value.strip().lower().replace(" ", "-")
    return re.sub(r"[^a-z0-9_-]+", "-", normalized).strip("-")


def full_layer(layer: object, canvas: tuple[int, int]) -> Image.Image:
    result = Image.new("RGBA", canvas, (0, 0, 0, 0))
    image = layer.composite().convert("RGBA")
    left, top, _, _ = layer.bbox
    result.alpha_composite(image, (left, top))
    return result


def map_from_square(image: Image.Image, target: tuple[int, int]) -> Image.Image:
    """Map the square See-through canvas back onto the original portrait."""

    width, height = target
    padded = max(width, height)
    mapped = image.resize((padded, padded), Image.Resampling.LANCZOS)
    left = (padded - width) // 2
    top = (padded - height) // 2
    return mapped.crop((left, top, left + width, top + height))


def bbox(alpha: np.ndarray) -> list[int] | None:
    ys, xs = np.where(alpha > 12)
    if not len(xs):
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1)]


def split_pair(image: np.ndarray, center_x: int) -> tuple[np.ndarray, np.ndarray]:
    """Split disconnected left/right limbs without cutting the source art."""

    viewer_left = image.copy()
    viewer_right = image.copy()
    viewer_left[:, center_x:, 3] = 0
    viewer_right[:, :center_x, 3] = 0
    # Character-right appears on the viewer's left in a front-facing image.
    return viewer_left, viewer_right


def calculate_background(source: np.ndarray) -> np.ndarray:
    corners = np.concatenate(
        [
            source[:16, :16, :3].reshape(-1, 3),
            source[:16, -16:, :3].reshape(-1, 3),
            source[-16:, :16, :3].reshape(-1, 3),
            source[-16:, -16:, :3].reshape(-1, 3),
        ]
    )
    background = np.median(corners, axis=0)
    distance = np.max(np.abs(source[..., :3].astype(np.int16) - background), axis=2)
    return distance > 12


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--psd", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()

    source_image = Image.open(args.source).convert("RGBA")
    source = np.asarray(source_image).copy()
    width, height = source_image.size
    figure = calculate_background(source)

    psd = PSDImage.open(args.psd)
    layers: dict[str, np.ndarray] = {}
    for layer in psd:
        name = slug(layer.name.rstrip("\x00"))
        mapped = map_from_square(full_layer(layer, psd.size), source_image.size)
        layers[name] = np.asarray(mapped).copy()

    # Reproject the approved high-resolution pixels onto the semantically
    # visible owner of each pixel. Hidden/inpainted regions keep the model's
    # generated colour, so motion never reveals an empty hole.
    semantic_top_to_bottom = list(reversed(DRAW_ORDER))
    claimed = np.zeros((height, width), dtype=bool)
    for name in semantic_top_to_bottom:
        base_name = name.rsplit("-", 1)[0] if name.endswith(("-l", "-r")) else name
        layer_name = name if name in layers else base_name
        rgba = layers.get(layer_name)
        if rgba is None:
            continue
        alpha = rgba[..., 3]
        own = (alpha > 12) & ~claimed & figure
        rgba[own, :3] = source[own, :3]
        claimed |= alpha >= 96

    center_x = width // 2
    for combined in ("legwear", "footwear"):
        if combined not in layers:
            continue
        right, left = split_pair(layers.pop(combined), center_x)
        layers[f"{combined}-r"] = right
        layers[f"{combined}-l"] = left

    args.out.mkdir(parents=True, exist_ok=True)
    parts: dict[str, dict[str, object]] = {}
    written_order: list[str] = []
    for name in DRAW_ORDER:
        rgba = layers.get(name)
        bounds = None if rgba is None else bbox(rgba[..., 3])
        if rgba is None or bounds is None:
            continue
        destination = args.out / f"{name}.png"
        left, top, right, bottom = bounds
        Image.fromarray(rgba[top:bottom, left:right], "RGBA").save(
            destination, optimize=True
        )
        parts[name] = {
            "file": destination.name,
            "bbox": bounds,
        }
        written_order.append(name)

    def part_bbox(name: str) -> list[int] | None:
        value = parts.get(name)
        return value["bbox"] if value else None

    manifest = {
        "version": 1,
        "canvas": {"width": width, "height": height},
        "source": {
            "image": args.source.name,
            "decomposition": "shitagaki-lab/see-through",
            "runtime": "native-wpf-layer-compositor",
        },
        "draw_order": written_order,
        "parts": parts,
        "anchors": {
            "face": part_bbox("face"),
            "left_eye": part_bbox("eyewhite-l"),
            "right_eye": part_bbox("eyewhite-r"),
            "mouth": part_bbox("mouth"),
            "neck": part_bbox("neck"),
        },
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if args.preview:
        preview = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        for name in written_order:
            preview.alpha_composite(Image.fromarray(layers[name], "RGBA"))
        args.preview.parent.mkdir(parents=True, exist_ok=True)
        preview.save(args.preview, optimize=True)
    print(f"Wrote {len(written_order)} layers to {args.out}")
    print(f"Manifest: {args.manifest}")
    if args.preview:
        print(f"Preview: {args.preview}")


if __name__ == "__main__":
    main()
