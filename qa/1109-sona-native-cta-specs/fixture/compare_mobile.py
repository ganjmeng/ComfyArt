"""Create the compact visual index from the locked 390px acceptance screenshots."""

from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont


source, output = map(Path, sys.argv[1:])
surface = Image.new("RGB", (1140, 858), "#f3f1ed")
pen = ImageDraw.Draw(surface)
font = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
title = ImageFont.truetype(font, 26, index=2)
label = ImageFont.truetype(font, 19, index=2)
detail = ImageFont.truetype(font, 17, index=2)


def use_image(name, x, y):
    with Image.open(source / name) as image:
        width = 340
        scaled = image.convert("RGB").resize((width, round(image.height * width / image.width)), Image.Resampling.LANCZOS)
        surface.paste(scaled, (x, y))


pen.text((36, 18), "声屿 SONA Mini 2 · 390 px 原生预览回测", font=title, fill="#171e24")
pen.text((36, 61), "已付规格原图 · 等宽缩放", font=label, fill="#171e24")
pen.text((400, 61), "原生首屏 · 点击「查看规格」", font=label, fill="#171e24")
pen.text((764, 61), "原生规格表 · 点击后", font=label, fill="#171e24")
use_image("390-before-paid-specs.png", 36, 100)
use_image("390-after-native-hero.png", 400, 100)
use_image("390-after-native-specs.png", 764, 100)
pen.text((36, 313), "缩放后附注墨迹高度 7 px", font=detail, fill="#46545e")
pen.text((36, 348), "新版附注各行 14–18 px", font=detail, fill="#46545e")
pen.text((36, 384), "同一已付首屏产品原件", font=detail, fill="#46545e")
surface.save(output, quality=88, optimize=True)
