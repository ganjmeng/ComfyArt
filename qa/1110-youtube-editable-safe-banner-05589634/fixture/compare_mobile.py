"""Lay out the captured mobile crops without resampling them again."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("run", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
run = args.run
data = json.loads((run / "receipt.json").read_text())
canvas = Image.new("RGB", (904, 471), "#eef2f6")
draw = ImageDraw.Draw(canvas)
regular = ImageFont.truetype("DejaVuSans.ttf", 16)
small = ImageFont.truetype("DejaVuSans.ttf", 14)
bold = ImageFont.truetype("DejaVuSans-Bold.ttf", 22)
steel = "#34465c"
draw.text((24, 18), "Loomi Studio  /  same archived Lovart backdrop", font=bold, fill="#152337")
draw.text((24, 50), "Central 1546 × 423 crop  /  native preview at two mobile widths", font=regular, fill=steel)
draw.text((24, 88), "Previous flattened export", font=regular, fill="#152337")
draw.text((466, 88), "New editable export", font=regular, fill="#152337")
for width, top in ((320, 116), (390, 270)):
    key = f"mobile_{width}_ink_height_px"
    for x, name, side in ((24, "baseline", "baseline"), (466, "candidate", "native")):
        with Image.open(run / f"{width}-{name}.png") as shot:
            assert shot.width == width
            canvas.paste(shot.convert("RGB"), (x, top))
            heights = " / ".join(str(row[key]) for row in data[side])
            draw.text((x, top + shot.height + 10), f"{width} px viewport  ·  ink heights {heights} px",
                      font=small, fill=steel)
draw.text((24, 433), "Archive-based editable review  /  right paid direction remains unselected",
          font=small, fill=steel)
canvas.save(args.output, optimize=True)
