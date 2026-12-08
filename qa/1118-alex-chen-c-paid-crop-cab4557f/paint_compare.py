"""Render same-stage source comparison and a labeled native crop stress preview."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from crop_audit import (AVATAR_ELLIPSE, AVATAR_SAFE, LOVART_PANEL, LOVART_SHA, PAID_PANEL,
                        PAID_SHA, PORTRAIT, RENDER_SIZE, STRESS_X, load)

FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


def rounded_box(draw, box, fill="#ffffff"):
    draw.rounded_rectangle(box, radius=12, fill=fill)


def illustrate_source(sheet, source, bounds, x, y, overlay=None, portrait=None):
    view = source.crop(bounds)
    canvas = ImageOps.contain(view, (630, 170), Image.Resampling.LANCZOS)
    cy = y + (170 - canvas.height) // 2
    sheet.paste(canvas, (x, cy))
    draw = ImageDraw.Draw(sheet)
    for box, color in [(overlay, "#ffbb76"), (portrait, "#fd8a9b")]:
        if box is None:
            continue
        x0, y0, x1, y1 = box
        px0, py0, px1, py1 = bounds
        sx, sy = canvas.width / (px1 - px0), canvas.height / (py1 - py0)
        coords = (x + (x0 - px0) * sx, cy + (y0 - py0) * sy,
                  x + (x1 - px0) * sx, cy + (y1 - py0) * sy)
        draw.rectangle(coords, outline=color, width=3)


def stress_preview(native, display_width):
    copy = native.copy()
    draw = ImageDraw.Draw(copy)
    draw.ellipse(AVATAR_ELLIPSE, fill="#627487")
    draw.rectangle(AVATAR_SAFE, outline="#ffbb76", width=6)
    clip = copy.crop((STRESS_X[0], 0, STRESS_X[1], RENDER_SIZE[1]))
    return clip.resize((display_width, round(clip.height * display_width / clip.width)), Image.Resampling.LANCZOS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paid", type=Path)
    parser.add_argument("lovart", type=Path)
    parser.add_argument("audit", type=Path)
    parser.add_argument("native", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    paid = load(args.paid, PAID_SHA)
    left = load(args.lovart, LOVART_SHA)
    with Image.open(args.native) as image:
        assert image.size == RENDER_SIZE and image.format == "PNG"
        native = image.convert("RGB")
    audit = json.loads(args.audit.read_text())["conservative"]
    crop = audit["max_margin_portrait_free_mobile_crop"]

    sheet = Image.new("RGB", (1320, 587), "#edf1f6")
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.truetype(FONT, 24, index=2)
    heading = ImageFont.truetype(FONT, 18, index=2)
    caption = ImageFont.truetype(FONT, 15, index=2)
    draw.text((22, 14), "Alex Chen 方向 C · 选方向前实付原件与裁切审阅", font=title, fill="#1c2d42")
    rounded_box(draw, (14, 57, 1304, 288))
    left_x, right_x = 26, 672
    draw.text((left_x, 68), "Lovart 真实首板 · 左下有头像留位", font=heading, fill="#263a54")
    draw.text((right_x, 68), "ComfyArt 真实首板 · 右上有未经请求的人像", font=heading, fill="#263a54")
    illustrate_source(sheet, left, LOVART_PANEL, left_x, 93)
    illustrate_source(sheet, paid, PAID_PANEL, right_x, 93, crop, PORTRAIT)
    draw.text((left_x, 256), "原件均为 2048×1536。同简报、A/A/A、零参考。", font=caption, fill="#42546b")
    draw.text((right_x, 256), "黄色为最佳边距的 4:1 裁切，粉色为源图人像。", font=caption, fill="#42546b")
    rounded_box(draw, (14, 300, 1304, 571))
    draw.text((left_x, 317), "原生画布纯裁切 · 1584×396，保留栅格文案", font=heading, fill="#263a54")
    draw.text((907, 317), "320 px 压力预览 · 模拟头像", font=heading, fill="#263a54")
    sheet.paste(native.resize((832, 208), Image.Resampling.LANCZOS), (left_x, 350))
    mobile = stress_preview(native, 320)
    sheet.paste(mobile, (907, 361))
    draw.text((907, 469), "模拟圆未覆盖文字。", font=caption, fill="#42546b")
    draw.text((907, 493), "黄色保留区内仍有副句墨迹。", font=caption, fill="#42546b")
    draw.text((907, 517), "居中裁边后最近字边距约 3.3 px。", font=caption, fill="#42546b")
    draw.text((907, 541), "截图仅用于独立复核。", font=caption, fill="#42546b")
    sheet.save(args.output, quality=93, optimize=True)


if __name__ == "__main__":
    main()
