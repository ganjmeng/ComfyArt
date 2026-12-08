"""Make a compact three-way visual index from the paid image and native renders."""

import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont


original, run, destination = map(Path, sys.argv[1:])
data = json.loads((run / "receipt.json").read_text())
items = (
    (original, "实付原件", f"书封外接范围 {data['book_source_rectangle_share']:.2%}"),
    (run / "native-center-crop-preview.jpg", "原生居中裁切反例", f"{data['central_crop_projected_share']:.2%} · 线轴和剪刀继续被裁"),
    (run / "native-book-local-1x.png", "原生局部放大", f"{data['native_projected_cover_share']:.2%} · 原有右侧工具逐像素保留"),
)
background = Image.new("RGB", (1206, 528), "#f3f0ea")
canvas = ImageDraw.Draw(background)
font = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
title = ImageFont.truetype(font, 28, index=2)
label = ImageFont.truetype(font, 22, index=2)
detail = ImageFont.truetype(font, 17, index=2)
ink = "#1f2327"
canvas.text((24, 14), "THREAD & WOOL · 同源书封构图复验", font=title, fill=ink)
for index, (path, description, measure) in enumerate(items):
    x = 24 + 392 * index
    canvas.text((x, 58), description, font=label, fill=ink)
    with Image.open(path) as source:
        background.paste(source.convert("RGB").resize((373, 373), Image.Resampling.LANCZOS), (x, 94))
    canvas.text((x, 477), measure, font=detail, fill=ink)
background.save(destination, quality=88, optimize=True)
