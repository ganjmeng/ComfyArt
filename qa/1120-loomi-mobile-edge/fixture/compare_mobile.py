"""Create a small review image from the two native render thumbnails with the rail mask."""

import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

source, destination = map(Path, sys.argv[1:3])
width = int(sys.argv[3])
measurements = json.loads((source / "receipt.json").read_text())["mobile"][str(width)]
with Image.open(source / f"{width}-before-right-rail.jpg") as before:
    height = before.height
surface = Image.new("RGB", (width * 2 + 66, height + 149), "#f3f1ed")
draw = ImageDraw.Draw(surface)
font_file = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
title = ImageFont.truetype(font_file, 22, index=2)
subtitle = ImageFont.truetype(font_file, 16, index=2)
text_color = "#171e24"
draw.text((22, 11), f"Loomi · {width} px 右缘压力对照", fill=text_color, font=title)
draw.text((22, 47), "右侧深色条为 16 px 模拟遮挡，不写入导出图。", fill=text_color, font=subtitle)
for key, x, label in (("before", 22, "原生旧版"), ("after", 44 + width, "原生重排")):
    draw.text((x, 78), label, fill=text_color, font=subtitle)
    with Image.open(source / f"{width}-{key}-right-rail.jpg") as image:
        surface.paste(image, (x, 104))
    ink = measurements[key]
    draw.text((x, height + 116), f"遮挡 {ink['ink_in_simulated_right_rail']} 个 CTA 墨迹像素", fill=text_color, font=subtitle)
surface.save(destination, quality=87, optimize=True)
