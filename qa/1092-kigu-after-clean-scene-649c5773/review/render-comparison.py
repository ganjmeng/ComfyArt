"""Make a side-by-side review sheet while preserving the source files."""

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def render(sources, output):
    background = "#f1f1ee"
    sheet = Image.new("RGB", (1340, 1010), background)
    draw = ImageDraw.Draw(sheet)
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    title = ImageFont.truetype(font_path, 27)
    annotation = ImageFont.truetype(font_path, 16)
    headings = ("Lovart · frozen original", "ComfyArt · corrective paid After")
    assets = {}
    for column, (label, source) in enumerate(zip(headings, sources, strict=True)):
        x = 32 + column * 657
        with Image.open(source) as original:
            preview = original.convert("RGB")
            width, height = original.size
            encoding = original.format
        preview.thumbnail((620, 918), Image.Resampling.LANCZOS)
        draw.text((x, 18), label, font=title, fill="#20242a")
        draw.text((x, 56), f"{width} × {height} · {encoding}", font=annotation, fill="#48535e")
        center_x = x + (620 - preview.width) // 2
        center_y = 76 + (918 - preview.height) // 2
        sheet.paste(preview, (center_x, center_y))
        with source.open("rb") as handle:
            assets[label] = {"filename": source.name, "pixels": [width, height], "format": encoding,
                             "sha256": hashlib.file_digest(handle, "sha256").hexdigest()}
    output.mkdir(parents=True, exist_ok=True)
    sheet.save(output / "kigu-after-comparison.jpg", quality=92, optimize=True, subsampling=0)
    (output / "originals.json").write_text(json.dumps(assets, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lovart", type=Path)
    parser.add_argument("comfyart", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    render((args.lovart, args.comfyart), args.output)
