"""Compose original stills or extracted video frames into a labeled contact sheet."""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path)
parser.add_argument("--tile", action="append", nargs=2, required=True, metavar=("LABEL", "IMAGE"))
args = parser.parse_args()

font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 22)
tile_size = (path_width, path_height) = (576, 768)
padding = 20
caption_height = 64
canvas = Image.new("RGB", (padding + len(args.tile) * (path_width + padding),
                           path_height + caption_height + 2 * padding), "#161412")
draw = ImageDraw.Draw(canvas)
for index, (label, path) in enumerate(args.tile):
    with Image.open(path) as original:
        corrected = ImageOps.exif_transpose(original).convert("RGB")
        width, height = corrected.size
        shown = ImageOps.contain(corrected, tile_size, Image.Resampling.LANCZOS)
    left = padding + index * (path_width + padding)
    draw.text((left, padding), label, font=font, fill="#faf4e8")
    draw.text((left, padding + 29), f"{width} × {height}", font=font, fill="#c7beaf")
    canvas.paste(shown, (left + (path_width - shown.width) // 2,
                         padding + caption_height + (path_height - shown.height) // 2))

canvas.save(args.output)
