#!/usr/bin/env python3
"""Record reproducible color and scale observations for a raster logo comparison."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps


SOURCE_SHA = "8fbf521622f6e3fb8aca6bfaf406e5db555d99a87ae2c7583457cfa62a7319b1"
LOVART_SHA = "544e0493d26e282b578ffeb1c27d249f1200cfe10b3cea51a8a867fc3c7d95d8"
SCALES = (128, 64, 32, 24)


def load(path, expected_sha=None):
    digest = sha256(path.read_bytes()).hexdigest()
    if expected_sha and digest != expected_sha:
        raise ValueError(f"Frozen original changed: {path.name}")
    with Image.open(path) as file:
        image = file.convert("RGBA")
        return image, {"file": path.name, "sha256": digest, "format": file.format, "pixels": list(file.size)}


def fraction(mask):
    return round(float(np.mean(mask)), 6)


def measure(image):
    rgba = np.asarray(image)
    rgb = rgba[:, :, :3]
    alpha = rgba[:, :, 3]
    height, width = rgb.shape[:2]
    margin = round(min(height, width) * 0.05)
    border = np.zeros((height, width), dtype=bool)
    border[:margin] = border[-margin:] = True
    border[:, :margin] = border[:, -margin:] = True
    black = np.max(rgb, axis=2) <= 64
    neutral = np.max(rgb, axis=2) - np.min(rgb, axis=2) <= 3
    return {
        "opaque_fraction": fraction(alpha == 255),
        "dark_area_rgb_max_at_most_64_fraction": fraction(black),
        "neutral_rgb_range_at_most_3_fraction": fraction(neutral),
        "border_5pct_pure_white_fraction": fraction(np.all(rgb[border] == 255, axis=1)),
        "border_5pct_near_white_all_channels_at_least_247_fraction": fraction(np.all(rgb[border] >= 247, axis=1)),
    }


def comparison(items, output):
    sheet = Image.new("RGB", (1016, 589), "#e8ebee")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype("DejaVuSans.ttf", 14)
    title_font = ImageFont.truetype("DejaVuSans-Bold.ttf", 19)
    draw.text((16, 13), "KIGU - frozen photo and original logo outputs", fill="#202831", font=title_font)
    for column, (label, image) in enumerate(items):
        x = 16 + column * 336
        draw.text((x, 50), label, fill="#202831", font=font)
        canvas = (x, 75, x + 320, 395)
        draw.rectangle(canvas, fill="#ffffff")
        thumb = ImageOps.contain(image, (320, 320), Image.Resampling.LANCZOS)
        sheet.paste(thumb, (x + (320 - thumb.width) // 2, 75 + (320 - thumb.height) // 2), thumb)
        if column == 0:
            continue
        left = x
        for side in SCALES:
            thumb = ImageOps.contain(image, (side, side), Image.Resampling.LANCZOS)
            draw.rectangle((left, 422, left + side - 1, 422 + side - 1), fill="#ffffff")
            sheet.paste(thumb, (left + (side - thumb.width) // 2, 422 + (side - thumb.height) // 2), thumb)
            draw.text((left, 557), f"{side}px", fill="#34424d", font=font)
            left += side + 24
    sheet.save(output, quality=94)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("lovart", type=Path)
    parser.add_argument("comfyart", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    source, source_meta = load(args.source, SOURCE_SHA)
    left, left_meta = load(args.lovart, LOVART_SHA)
    right, right_meta = load(args.comfyart)
    result = {
        "method": "Full original RGB, no crop or recolor. Border is outer 5% on each side. Fractions are diagnostics, not pass thresholds.",
        "input": source_meta,
        "lovart": {**left_meta, **measure(left)},
        "comfyart": {**right_meta, **measure(right)},
        "thumbnail_sizes": list(SCALES),
    }
    (args.output / "image-measurements.json").write_text(json.dumps(result, indent=2) + "\n")
    comparison([("Frozen input", source), ("Lovart original", left), ("ComfyArt original", right)],
               args.output / "real-logo-comparison.jpg")


if __name__ == "__main__":
    main()
