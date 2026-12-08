"""Compose the 320 px QA witness from actual native PNG-derived views."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--footer", type=Path)
    args = parser.parse_args()
    receipt = json.loads((args.run / "receipt.json").read_text())
    with Image.open(args.run / "320-before-stress.jpg") as file:
        width, height = file.size
    assert (width, height) == (320, 569)
    stats = receipt["mobile"]["320"]
    panels = [
        ("既有角落版", args.run / "320-before-stress.jpg", stats["before"]),
        ("放大可编辑 CTA", args.run / "320-after-stress.jpg", stats["after"]),
    ]
    footer_stats = None
    if args.footer:
        alternate = json.loads((args.footer / "receipt.json").read_text())
        assert alternate["primary_cta_only_export_sha256"] == receipt["reframed_export_sha256"]
        footer_stats = alternate["footer_alternative_mobile"]["320"]["after"]
        panels.append(("备选 · 底贴同带收纳", args.footer / "320-footer-alternative-stress.jpg", stats["after"]))
    sheet = Image.new("RGB", (702 if footer_stats is None else 1048, 774), "#f3eeeb")
    draw = ImageDraw.Draw(sheet)
    headline = ImageFont.truetype(FONT, 22, index=2)
    subtitle = ImageFont.truetype(FONT, 17, index=2)
    body = ImageFont.truetype(FONT, 14, index=2)
    ink = "#32231f"
    subdued = "#6f564d"
    draw.text((18, 11), "Loomi 直播侧贴 · Editable CTA and safe margins", font=headline, fill=ink)
    draw.text((18, 47), "320 px 等宽对照 · 含右侧 16 px 与下方 20% 模拟遮挡", font=body, fill=subdued)
    for i, (heading, path, details) in enumerate(panels):
        x = 18 + 346 * i
        draw.text((x, 78), heading, font=subtitle, fill=ink)
        with Image.open(path) as view:
            assert view.size == (width, height)
            sheet.paste(view, (x, 109))
        draw.text((x, 687), f"CTA 字高 {details['ink_height_px']} px · 右留白 {details['cta_clearance_from_right_rail_px']} px",
                  font=body, fill=ink)
        if i == 2:
            draw.text((x, 711), f"底贴字高 {footer_stats['ink_height_px']} px · 无遮挡", font=body, fill=ink)
    draw.text((18, 746), "灰黑遮罩仅为压力测试。真实播放器布局及整套贴片仍待签收。", font=body, fill=subdued)
    sheet.save(args.output, quality=93, optimize=True)


if __name__ == "__main__":
    main()
