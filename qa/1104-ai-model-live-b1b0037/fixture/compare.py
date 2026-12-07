"""Build a three-way visual QA sheet and gather geometry from the original PNGs."""

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageStat


def describe(path):
    with Image.open(path) as image:
        original_width, original_height = image.size
        light = image.convert("L")
        width, height = light.size
        strip = light.crop((round(width * .72), 0, width, round(height * .75)))
        top = light.crop((0, 0, width, round(height * .23)))
        near_white_fraction = lambda crop: round(sum(crop.histogram()[250:]) / (crop.width * crop.height), 6)
        return {
            "width": original_width,
            "height": original_height,
            "difference_from_3_4_width_percent": round((width / (height * .75) - 1) * 100, 4),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "right_28pct_upper_75pct_white_fraction_y250": near_white_fraction(strip),
            "right_28pct_upper_75pct_median_gray": ImageStat.Stat(strip).median[0],
            "top_23pct_white_fraction_y250": near_white_fraction(top),
        }


def build_sheet(paths, labels, measurements, output):
    panel_width = 302
    panel_height = 390
    gutter = 16
    header = 38
    sheet = Image.new(
        "RGB", (len(paths) * panel_width + (len(paths) + 1) * gutter, header + panel_height + gutter * 2),
        "#efefed",
    )
    draw = ImageDraw.Draw(sheet)
    for index, (path, label, metrics) in enumerate(zip(paths, labels, measurements)):
        left = gutter + index * (panel_width + gutter)
        draw.text((left, gutter), label, fill="#242424")
        draw.text((left, gutter + 16), f"{metrics['width']} x {metrics['height']} PNG", fill="#434343")
        with Image.open(path) as original:
            preview = original.convert("RGB")
            preview.thumbnail((panel_width, panel_height), Image.Resampling.LANCZOS)
            position = (left + (panel_width - preview.width) // 2, header + gutter)
            sheet.paste(preview, position)
            draw.rectangle(
                (*position, position[0] + preview.width, position[1] + preview.height),
                outline="#d3d2ce",
            )
    sheet.save(output, quality=92, optimize=True, subsampling=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lovart", type=Path)
    parser.add_argument("historical", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--current", type=Path)
    args = parser.parse_args()
    paths = [args.lovart, args.historical]
    labels = ["Lovart / frozen paid original", "ComfyArt / historical paid original"]
    if args.current:
        paths.append(args.current)
        labels.append("ComfyArt / current native paid original")
    measurements = [describe(path) for path in paths]
    args.output.mkdir(parents=True, exist_ok=True)
    build_sheet(paths, labels, measurements, args.output / "paid-original-comparison.jpg")
    (args.output / "pixel-measurements.json").write_text(
        json.dumps(dict(zip(labels, measurements)), indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
