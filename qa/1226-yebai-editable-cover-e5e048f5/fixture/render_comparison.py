"""Lay out archived Stage 1 B boards and the separate QA continuation."""
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

font_path = '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
title_font = ImageFont.truetype(font_path, 24)
caption_font = ImageFont.truetype(font_path, 18)
page = Image.new('RGB', (1450, 550), '#ECE8DF')
draw = ImageDraw.Draw(page)
slots = [
    (28, 535, 300, 'Lovart  ·  B 方向板', 'Stage 1  ·  实付原件缩图'),
    (585, 535, 300, 'ComfyArt  ·  B 方向板', 'Stage 1  ·  实付原件缩图'),
    (1144, 278, 371, 'ComfyArt  ·  可编辑竖封', 'QA 试排  ·  复用已归档 B'),
]
for path, (x, width, height, title, caption) in zip(sys.argv[1:4], slots):
    draw.text((x, 25), title, fill='#17160F', font=title_font)
    draw.text((x, 62), caption, fill='#53534A', font=caption_font)
    with Image.open(path) as original:
        source = original.convert('RGB')
        source.thumbnail((width, height), Image.Resampling.LANCZOS)
        page.paste(source, (x, 110))
draw.line((1129, 28, 1129, 481), fill='#B0A99C', width=1)
draw.text((28, 456), '两张同阶段方向板', fill='#35382A', font=caption_font)
draw.text((585, 456), '竖封从 B 板左下无字人像裁出，可编辑。', fill='#35382A', font=caption_font)
draw.text((1144, 495), '正式 Stage 2 待验', fill='#35382A', font=caption_font)
page.save(Path(sys.argv[4]), quality=93, optimize=True)
