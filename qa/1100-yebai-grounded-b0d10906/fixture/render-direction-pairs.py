#!/usr/bin/env python3
"""Build a review plate from three canonical left/right direction PNGs."""

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
PAD, WIDTH, HEIGHT = 22, 730, 411
ROW = HEIGHT + 55


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Frozen Lovart directory containing turn2-0#.png")
    parser.add_argument("paid", type=Path, help="Verified ComfyArt directory containing board-0#.png")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    left = [args.archive / f"turn2-0{i}.png" for i in (2, 3, 1)]
    right = [args.paid / f"board-0{i}.png" for i in (1, 2, 3)]
    sheet = Image.new("RGB", (2 * WIDTH + 3 * PAD, 3 * ROW + 69), "#f0f1ef")
    draw = ImageDraw.Draw(sheet)
    heading = ImageFont.truetype(FONT, 26)
    label = ImageFont.truetype(FONT, 17)
    for column, title in enumerate(("Lovart · frozen original", "ComfyArt · paid original")):
        draw.text((PAD + column * (WIDTH + PAD), 15), title, fill="#242b30", font=heading)
    records = []
    for row, (a, b) in enumerate(zip(left, right, strict=True)):
        record = {"direction": "ABC"[row]}
        y = 64 + row * ROW
        for col, (key, file) in enumerate((("lovart", a), ("comfyart", b))):
            x = PAD + col * (WIDTH + PAD)
            with Image.open(file) as image:
                if image.format != "PNG" or image.width * 9 != image.height * 16:
                    raise ValueError(f"Direction source is not a 16:9 PNG: {file.name}")
                size = image.size
                preview = image.convert("RGB")
                preview.thumbnail((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
            with file.open("rb") as source:
                record[key] = {"file": file.name, "pixels": size, "sha256": hashlib.file_digest(source, "sha256").hexdigest()}
            draw.text((x, y), f'{record["direction"]}   {size[0]} × {size[1]}', fill="#34404a", font=label)
            sheet.paste(preview, (x + (WIDTH - preview.width) // 2, y + 31))
        records.append(record)
    args.output.mkdir(parents=True, exist_ok=True)
    sheet.save(args.output / "yebai-direction-comparison.jpg", quality=92, optimize=True, subsampling=0)
    (args.output / "direction-originals.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
