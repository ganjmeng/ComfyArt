"""Render an unchanged inspection sheet of two board artifacts."""
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

BOXES = ((1040, 245, 1300, 675), (890, 980, 1390, 1455), (344, 1785, 594, 2200))
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def compare(paid, proposed, output):
    boards = [Image.open(file).convert("RGB") for file in (paid, proposed)]
    assert all(board.size == (1568, 2352) for board in boards)
    labels = ("Paid hard paste · original", "Offline inward taper · same paid crop")
    font = ImageFont.truetype(FONT, 18)
    margin, header = 16, 37
    scaled = [board.resize((533, 800), Image.Resampling.LANCZOS) for board in boards]
    sheet = Image.new("RGB", (2 * 533 + 3 * margin, 800 + header + margin), "#f3f3f1")
    draw = ImageDraw.Draw(sheet)
    for index, board in enumerate(scaled):
        x = margin + index * (533 + margin)
        draw.text((x, 8), labels[index], fill="#222222", font=font)
        sheet.paste(board, (x, header))
    sheet.save(output / "boards-long-edge-800.jpg", quality=94, subsampling=0)
    for role, box in zip("ABC", BOXES, strict=True):
        label_crops = [board.crop(box) for board in boards]
        w, h = [size * 2 for size in label_crops[0].size]
        sheet = Image.new("RGB", (2 * w + 3 * margin, h + header + margin), "#f3f3f1")
        draw = ImageDraw.Draw(sheet)
        for index, crop in enumerate(label_crops):
            x = margin + index * (w + margin)
            draw.text((x, 8), f"{role} · {labels[index]}", fill="#222222", font=font)
            sheet.paste(crop.resize((w, h), Image.Resampling.NEAREST), (x, header))
        sheet.save(output / f"label-{role}-2x.jpg", quality=95, subsampling=0)


if __name__ == "__main__":
    paid, proposed, output = map(Path, sys.argv[1:])
    output.mkdir(exist_ok=False)
    compare(paid, proposed, output)
