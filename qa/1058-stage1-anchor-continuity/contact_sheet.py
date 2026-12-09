#!/usr/bin/env python3
"""Verify all four archived originals and render a proportional nine-tile contact sheet."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
BACKGROUND = "#f1f0ec"
INK = "#20272b"
MUTED = "#4b565c"
WIDTH = 390
GUTTER = 18
PADDING = 24
TITLE_HEIGHT = 62
ITEM_HEADER = 48
ROW_GAP = 20


def load_verified(roots, sources):
    images = {}
    for name, record in sources.items():
        path = roots[record["root"]] / record["path"]
        data = path.read_bytes()
        if sha256(data).hexdigest() != record["sha256"]:
            raise ValueError(f"Original SHA-256 changed: {path}")
        with Image.open(BytesIO(data)) as image:
            if [*image.size] != record["dimensions"] or image.format != record["format"]:
                raise ValueError(f"Original dimensions or format changed: {path}")
            images[name] = image.convert("RGB")
    return images


def display_size(pixels):
    w, h = pixels
    return WIDTH, round(h * WIDTH / w)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("shared", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", default="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    args = parser.parse_args()
    evidence = json.loads((HERE / "receipt.json").read_text())
    images = load_verified({"shared": args.shared, "archive": args.archive}, evidence["sources"])

    labels = {
        "lovart": ("Lovart", ["Commute", "Proof", "Outdoors"]),
        "comfyart": ("ComfyArt", ["Studio", "Morning", "Graphic", "Macro"]),
    }
    rows = []
    for side, (side_label, scene_labels) in labels.items():
        tiles = [(f"{side_label} 1A  |  Product anchor", images[f"{side}_1a"])]
        board = images[f"{side}_1b"]
        cells = [cell for cell in evidence["cells"] if cell["side"] == side]
        if [cell["order"] for cell in cells] != list(range(1, len(scene_labels) + 1)):
            raise ValueError(f"{side} cells missing or out of source order")
        if sum((c["box_xyxy"][2]-c["box_xyxy"][0])*(c["box_xyxy"][3]-c["box_xyxy"][1]) for c in cells) != board.width*board.height:
            raise ValueError(f"{side} full board is not represented")
        for cell, label in zip(cells, scene_labels):
            tiles.append((f'{side_label} 1B  |  {cell["order"]:02d}  {label}', board.crop(cell["box_xyxy"])))
        rows.append(tiles)

    # Keep rows compact without distorting the different source aspect ratios.
    row_heights = [ITEM_HEADER + max(display_size(tile.size)[1] for _, tile in row) for row in rows]
    cols = max(map(len, rows))
    size = (2 * PADDING + cols * WIDTH + (cols - 1) * GUTTER,
            2 * PADDING + TITLE_HEIGHT + ROW_GAP + sum(row_heights))
    sheet = Image.new("RGB", size, BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.truetype(args.font, 28)
    caption = ImageFont.truetype(args.font, 17)
    item = ImageFont.truetype(args.font, 20)
    draw.text((PADDING, PADDING - 6), "AEROBREW Mini | Stage 1 product continuity", font=title, fill=INK)
    draw.text((PADDING, PADDING + 33), "All original directions in source order. Every anchor and board cell is 390 px wide; original aspect retained.", font=caption, fill=MUTED)
    y = PADDING + TITLE_HEIGHT
    for row, row_height in zip(rows, row_heights):
        for index, (label, tile) in enumerate(row):
            x = PADDING + index * (WIDTH + GUTTER)
            draw.text((x, y + 8), label, font=item, fill=INK)
            sheet.paste(tile.resize(display_size(tile.size), Image.Resampling.LANCZOS), (x, y + ITEM_HEADER))
        y += row_height + ROW_GAP
    sheet.save(args.output, format="JPEG", quality=88, subsampling=0, optimize=True)


if __name__ == "__main__":
    main()
