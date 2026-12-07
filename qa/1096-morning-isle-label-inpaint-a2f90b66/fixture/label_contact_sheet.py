#!/usr/bin/env python3
"""Render matched source-pixel label crops without altering either board PNG."""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


BOXES = ((1040, 245, 1300, 675), (890, 980, 1390, 1455), (344, 1785, 594, 2200))
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOARD_PIXELS = (1568, 2352)


def draw_sheet(before, after):
    row_height = 513
    sheet = Image.new("RGB", (1145, row_height * 2), "#f3f3f1")
    draw = ImageDraw.Draw(sheet)
    title_font = ImageFont.truetype(FONT, 17)
    font = ImageFont.truetype(FONT, 15)
    for row, (board, caption) in enumerate(((before, "Paid board before inpaint"), (after, "Native inpaint output"))):
        y = row * row_height
        draw.text((16, y + 8), caption, fill="#242b31", font=title_font)
        x = 16
        for label, box in zip("ABC", BOXES, strict=True):
            crop = board.crop(box).convert("RGB")
            draw.text((x, y + 32), label, fill="#242b31", font=font)
            sheet.paste(crop, (x, y + 53))
            x += crop.width + 22
    return sheet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with Image.open(args.before) as before, Image.open(args.after) as after:
        if before.size != BOARD_PIXELS or after.size != BOARD_PIXELS:
            raise ValueError("Both boards must match the pinned dimensions")
        draw_sheet(before, after).save(args.output, quality=94, subsampling=0, optimize=True)


if __name__ == "__main__":
    main()
