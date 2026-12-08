"""Compose the 320 px QA witness from the two actual native PNG-derived views."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    receipt = json.loads((args.run / "receipt.json").read_text())
    styles = ("before", "after")
    with Image.open(args.run / "320-before-stress.jpg") as file:
        width, height = file.size
    assert (width, height) == (320, 569)
    stats = receipt["mobile"]["320"]
    sheet = Image.new("RGB", (702, 759), "#f3eeeb")
    draw = ImageDraw.Draw(sheet)
    headline = ImageFont.truetype(FONT, 22, index=2)
    subtitle = ImageFont.truetype(FONT, 17, index=2)
    body = ImageFont.truetype(FONT, 14, index=2)
    ink = "#32231f"
    subdued = "#6f564d"
    draw.text((18, 11), "Loomi 直播侧贴 · Mobile CTA clearance", font=headline, fill=ink)
    draw.text((18, 47), "320 px 等宽对照 · 含右侧 16 px 与下方 20% 模拟遮挡", font=body, fill=subdued)
    for x, heading, section in zip((18, 364), ("既有右缘重排", "同源侧贴新试排"), styles, strict=True):
        details = stats[section]
        draw.text((x, 78), heading, font=subtitle, fill=ink)
        with Image.open(args.run / f"320-{section}-stress.jpg") as view:
            assert view.size == (width, height)
            sheet.paste(view, (x, 109))
        draw.text((x, 688), f"{details['ink_in_either_overlay']} 个 CTA 墨迹像素被覆盖", font=body, fill=ink)
    draw.text((18, 725), "灰黑遮罩仅为压力测试。真实播放器布局及整套贴片仍待签收。", font=body, fill=subdued)
    sheet.save(args.output, quality=93, optimize=True)


if __name__ == "__main__":
    main()
