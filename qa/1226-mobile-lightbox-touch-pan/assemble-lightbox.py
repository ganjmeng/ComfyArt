"""Assemble two widths of actual Chromium before/after screens for one review image."""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("shots", type=Path)
parser.add_argument("output", type=Path)
parser.add_argument("title")
args = parser.parse_args()
regular = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 16)
bold = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 21)
canvas = Image.new("RGB", (846, 790), "#f2f3f6")
draw = ImageDraw.Draw(canvas)
draw.text((24, 17), args.title, fill="#151c29", font=bold)
draw.text((24, 47), "Chromium touch input   /   305% image zoom", fill="#495468", font=regular)
draw.text((24, 80), "Before dragging", fill="#151c29", font=regular)
draw.text((432, 80), "After dragging to the right edge", fill="#151c29", font=regular)
for width, top in [(320, 109), (390, 443)]:
    for col, name in [(24, "centered"), (432, "right-detail")]:
        with Image.open(args.shots / f"{width}-{name}.png") as shot:
            assert shot.size == (width, 760), shot.size
            canvas.paste(shot.crop((0, 235, width, 516)), (col, top + 26))
    draw.text((24, top), f"{width}px viewport", fill="#495468", font=regular)
canvas.save(args.output, optimize=True)
