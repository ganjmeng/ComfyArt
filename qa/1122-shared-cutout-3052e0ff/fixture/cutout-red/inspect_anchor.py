"""QA screen for PNG format, exact pixels, a real background and solid subject."""

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image


def inspect_media(media, expected):
    with Image.open(media) as image:
        image.load()
        result = {
            "format": image.format,
            "mode": image.mode,
            "pixels": list(image.size),
            "pixels_match": image.size == expected,
            "alpha_extrema": None,
            "clear_pixels": 0,
            "solid_pixels": 0,
            "subject_bbox": None,
            "corner_alpha": None,
            "alpha_screen_pass": False,
        }
        # Converting RGB to RGBA invents an opaque channel. Avoid using such a
        # conversion as evidence of transparency.
        if "A" not in image.getbands() and "transparency" not in image.info:
            return result
        alpha = image.convert("RGBA").getchannel("A")
        histogram = alpha.histogram()
        width, height = image.size
        corners = [(0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1)]
        clear = histogram[0]
        solid = sum(histogram[224:])
        corner_alpha = [alpha.getpixel(point) for point in corners]
        bbox = alpha.point(lambda value: 255 if value >= 224 else 0).getbbox()
        min_pixels = width * height / 100
        result.update(
            alpha_extrema=list(alpha.getextrema()), clear_pixels=clear, solid_pixels=solid,
            corner_alpha=corner_alpha, subject_bbox=bbox,
            alpha_screen_pass=(
                image.format == "PNG" and image.size == expected and clear > min_pixels
                and solid > min_pixels and max(corner_alpha) == 0
            ),
        )
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--width", type=int, default=1366)
    parser.add_argument("--height", type=int, default=2048)
    args = parser.parse_args()
    report = inspect_media(args.image, (args.width, args.height))
    report["sha256"] = hashlib.sha256(args.image.read_bytes()).hexdigest()
    print(json.dumps(report, indent=2))
    return 0 if report["alpha_screen_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
