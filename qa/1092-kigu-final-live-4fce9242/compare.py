"""Render an audit sheet from the archived Lovart Final and a supplier original."""
from argparse import ArgumentParser
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
LOVART = Path("/workspace/scratch/comfyart-911-frozen-evidence/911/before-after/lovart/originals/turn2-03-final-16x9.png")

parser = ArgumentParser()
parser.add_argument("supplier_original", type=Path)
parser.add_argument("out", type=Path)
parser.add_argument("--lovart", type=Path, default=LOVART)
args = parser.parse_args()

args.out.mkdir(parents=True, exist_ok=True)
sources = [
    ("Lovart · 归档终稿", args.lovart),
    ("ComfyArt · WaveSpeed 原件", args.supplier_original),
]
panel_width = 1060
panel_height = 642
margin = 24
sheet = Image.new("RGB", (panel_width * 2 + margin * 3, panel_height + margin * 2), "#f4f0e9")
draw = ImageDraw.Draw(sheet)
font = ImageFont.truetype(FONT, 29)
small = ImageFont.truetype(FONT, 15)
records = []
for index, (label, path) in enumerate(sources):
    content = path.read_bytes()
    with Image.open(path) as original:
        size = original.size
        records.append({"label": label, "sha256": hashlib.sha256(content).hexdigest(),
                        "width": size[0], "height": size[1], "format": original.format})
        px = margin + index * (panel_width + margin)
        draw.text((px, 17), label, font=font, fill="#2c2925")
        draw.text((px + panel_width - 4, 26), f"{size[0]} × {size[1]}", font=small, anchor="rt", fill="#2c2925")
        display = ImageOps.contain(original.convert("RGB"), (panel_width, 595), Image.Resampling.LANCZOS)
        sheet.paste(display, (px + (panel_width - display.width) // 2, 66))
sheet.save(args.out / "lovart-comfyart-final.jpg", "JPEG", quality=93, subsampling=0, optimize=True)
(args.out / "comparison-sources.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n")
