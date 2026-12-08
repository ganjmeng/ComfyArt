"""Rebuild the archived C comparison from native exports and the Lovart original."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
AVATAR = (24, 160, 404, 540)
NATIVE_SIZE = (1584, 396)
DISPLAY_WIDTH = 320
LOVART_SHA = "09864ada95a068f99f078902960033a1b975f8b9e68d0c9d6c7d2f8b0c4fc6bb"


def load(path, expected, size, format):
    assert sha256(path.read_bytes()).hexdigest() == expected, path
    with Image.open(path) as image:
        assert image.size == size and image.format == format
        return image.convert("RGB")


def mobile(image, crop):
    avatar = image.copy()
    ImageDraw.Draw(avatar).ellipse(AVATAR, fill="#566c85")
    cut = avatar.crop((crop[0], 0, crop[1], image.height))
    return cut.resize((DISPLAY_WIDTH, round(cut.height * DISPLAY_WIDTH / cut.width)), Image.Resampling.LANCZOS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for item in ("lovart", "old", "new", "receipt", "sheet"):
        parser.add_argument(item, type=Path)
    args = parser.parse_args()
    data = json.loads(args.receipt.read_text())
    assert data["verified"] and data["right_direction_answer"] is None
    archive = load(args.lovart, LOVART_SHA, (4128, 1024), "JPEG")
    before = load(args.old, data["baseline_native_export_sha256"], NATIVE_SIZE, "PNG")
    after = load(args.new, data["preview_sha256"], NATIVE_SIZE, "PNG")
    width = data["after_crop_anchors"]["crop_width"]
    crop = (0, width)
    assert width == data["before_crop_anchors"]["crop_width"]
    assert data["before_crop_anchors"]["text_rightmost"] > crop[1] >= data["after_crop_anchors"]["text_rightmost"]

    sheet = Image.new("RGB", (760, 483), "#edf3f7")
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.truetype(FONT, 22, index=2)
    caption = ImageFont.truetype(FONT, 15, index=2)

    draw.text((20, 12), "Lovart 历史 C 真终稿 · 两行价值主张", font=title, fill="#183451")
    sheet.paste(archive.resize((720, 179), Image.Resampling.LANCZOS), (20, 49))
    draw.text((20, 235), "下方是 ComfyArt 独立预览。右侧实际方向卡仍待选。",
              font=caption, fill="#45607b")
    sections = (("既有单行 · 左对齐手机裁切", before, data["before_crop_anchors"]),
                ("可编辑双行 · 同一左对齐裁切", after, data["after_crop_anchors"]))
    for x, (header, picture, stats) in zip((20, 396), sections, strict=True):
        draw.text((x, 269), header, font=title, fill="#183451")
        sheet.paste(mobile(picture, crop), (x, 307))
        a = stats["anchor_positions_preserving_all_ink"]
        b = stats["anchor_positions_tested"]
        draw.text((x, 414), f"{a}/{b} 个裁切位置保留全部文字", font=caption, fill="#183451")
    draw.text((20, 452), "均为 320 px 模拟缩览。灰色头像仅用于压力检验。", font=caption, fill="#45607b")
    sheet.save(args.sheet, quality=93, optimize=True)


if __name__ == "__main__":
    main()
