"""Index three authentic renders and equal-scale close-ups for scoped design review."""

from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont


paid, scale_only, grip_study, destination = map(Path, sys.argv[1:])
board = Image.new("RGB", (978, 796), "#f2f0eb")
draw = ImageDraw.Draw(board)
font_path = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
heading = ImageFont.truetype(font_path, 27, index=2)
label = ImageFont.truetype(font_path, 18, index=2)
ink = "#192023"
draw.text((26, 16), "今日续命 · 同源右侧原生试画", fill=ink, font=heading)
for index, (source, title) in enumerate(
    ((paid, "实付原件 · 2.01 倍"), (scale_only, "原生比例修正 · 3.21 倍"),
     (grip_study, "原生握持修订 · 3.21 倍"))
):
    x = 26 + index * 310
    draw.text((x, 56), title, fill=ink, font=label)
    with Image.open(source) as image:
        board.paste(image.convert("RGB").resize((306, 306), Image.Resampling.LANCZOS), (x, 88))

draw.text((26, 409), "同坐标局部 · 原比例修正稿", fill=ink, font=label)
draw.text((500, 409), "同坐标局部 · 保留近手，新增托糖远手", fill=ink, font=label)
for x, path in ((26, scale_only), (500, grip_study)):
    with Image.open(path) as image:
        crop = image.crop((260, 650, 382, 742)).convert("RGB")
        board.paste(crop.resize((451, 340), Image.Resampling.LANCZOS), (x, 443))
board.save(destination, quality=90, optimize=True)
