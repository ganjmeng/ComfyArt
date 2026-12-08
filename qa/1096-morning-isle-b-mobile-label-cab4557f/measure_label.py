"""Quantify bottle-label image scale and sign legibility from exact native B exports."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


SOURCE_SHA = "da51224db2db5031a4f609e4f6cea9d99799f4690a2290942cdd195734e19302"
BASELINE_SHA = "f692a0dee749935a4902bd61ff56928cdb733b0865055e56cdd0a8867427d428"
LOVART_SHA = "43a16eb69de0bafd7f24553b6b5eb79cee3b005951e00fd4bdfeee729ef7e035"
PAID_ORIGINAL_SHA = "c51e2ce90d90c065a903c735b5c92f742b8524532fdc8c63720dc242fe815781"
STAGE_CROPS = ((0, 675, 1344, 1339), (0, 780, 1568, 1568))
CROP = (848, 796, 1568, 1540)
ORIGIN = (1160, 1020)
ANGLE = math.radians(22)
AXIS = (math.cos(ANGLE), math.sin(ANGLE))
LABEL_BOUNDS = {"brand_zh": (10, 2, 184, 37), "brand_en": (10, 40, 182, 62)}
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


def load(path, expected=None, size=(640, 800)):
    checksum = sha256(path.read_bytes()).hexdigest()
    if expected:
        assert checksum == expected
    with Image.open(path) as image:
        assert image.format == "PNG" and image.size == size
        return image.convert("RGB"), checksum


def frame_to_source(frame, display_size, photo):
    px, py, pw, ph = photo
    dw, dh = display_size
    fw, fh = frame
    left, top, right, bottom = CROP
    assert pw * (bottom - top) == ph * (right - left)
    x, y = np.meshgrid(np.arange(dw) + 0.5, np.arange(dh) + 0.5)
    return (left + (x * fw / dw - px) * (right - left) / pw,
            top + (y * fh / dh - py) * (bottom - top) / ph)


def regions(source_x, source_y):
    xx, yy = source_x - ORIGIN[0], source_y - ORIGIN[1]
    ux, uy = AXIS
    along = xx * ux + yy * uy
    normal = -xx * uy + yy * ux
    return along, normal


def measure(image, photo, display_width):
    fw, fh = image.size
    display = image.resize((display_width, round(fh * display_width / fw)), Image.Resampling.LANCZOS)
    x, y = frame_to_source(image.size, display.size, photo)
    along, normal = regions(x, y)
    rgb = np.asarray(display, dtype=np.int16)
    dark_ink = ((rgb[:, :, 2] - rgb[:, :, 0]) >= 16) & ((rgb @ np.array([0.2126, 0.7152, 0.0722])) < 145)
    scale = photo[2] / (CROP[2] - CROP[0]) * display_width / fw
    details = {}
    for name, (left, top, right, bottom) in LABEL_BOUNDS.items():
        region = ((along >= left) & (along < right) & (normal >= top) & (normal < bottom))
        ink = dark_ink & region
        assert np.count_nonzero(ink) >= 12, (name, display_width)
        positions = normal[ink]
        extent = np.percentile(positions, 95) - np.percentile(positions, 5)
        details[name] = {
            "dark_blue_ink_pixels": int(np.count_nonzero(ink)),
            "p05_to_p95_perpendicular_ink_support_px": round(float(extent * scale), 3),
            "projected_label_window_perpendicular_px": round((bottom - top) * scale, 3),
        }
    return display, {"viewport_pixels": list(display.size), "photo_width_at_viewport": photo[2] * display_width / fw,
                     "source_linear_magnification_at_viewport": round(scale, 6), "label": details}


def make_summary(stage_sources, images, measured, output):
    sheet = Image.new("RGB", (740, 746), "#f1f6f6")
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.truetype(FONT, 21, index=2)
    caption = ImageFont.truetype(FONT, 15, index=2)
    for i, (title_text, image, crop) in enumerate(zip(
        ("Lovart · 实付方向 B", "ComfyArt · 实付方向 B"), stage_sources, STAGE_CROPS, strict=True
    )):
        x = 22 + 365 * i
        preview = image.crop(crop)
        preview = preview.resize((320, round(preview.height * 320 / preview.width)), Image.Resampling.LANCZOS)
        draw.text((x, 12), title_text, font=title, fill="#193343")
        sheet.paste(preview, (x, 49))
    draw.text((22, 218), "原始阶段比较 · 两侧均待选向", font=caption, fill="#405667")
    for i, (name, display, stats) in enumerate(zip(("既有 4:5 手机稿", "原生试排 · 放大同一瓶图"), images, measured, strict=True)):
        x = 22 + 365 * i
        draw.text((x, 247), name, font=title, fill="#193343")
        sheet.paste(display, (x, 284))
        cn, en = (stats["label"][k]["p05_to_p95_perpendicular_ink_support_px"] for k in ("brand_zh", "brand_en"))
        draw.text((x, 693), f"同为 320 px · 瓶标字芯 {cn:.1f}／{en:.1f} px", font=caption, fill="#193343")
    draw.text((22, 722), "下排使用同一经过既有瓶标修复的 ComfyArt 裁片。",
              font=caption, fill="#405667")
    sheet.save(output, quality=94, optimize=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("lovart_original", "paid_original", "source", "before_mobile", "after_mobile", "layout", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    lovart, lovart_hash = load(args.lovart_original, LOVART_SHA, (1344, 2016))
    paid, paid_hash = load(args.paid_original, PAID_ORIGINAL_SHA, (1568, 2352))
    _, source_hash = load(args.source, SOURCE_SHA, (1568, 2352))
    before, baseline_hash = load(args.before_mobile, BASELINE_SHA)
    after, candidate_hash = load(args.after_mobile)
    before_placement = [110, 346, 420, 434]
    after_placement = json.loads(args.layout.read_text())["frames"]["mobile"]["photo"]
    results = {}
    for width in (320, 390):
        pre, old = measure(before, before_placement, width)
        post, current = measure(after, after_placement, width)
        results[str(width)] = {"before": old, "after": current}
        if width == 320:
            make_summary((lovart, paid), [pre, post], [old, current], args.output)
    print(json.dumps({
        "scope": "mobile stage-B derivative only, same exact source and crop, on-screen simulation",
        "same_stage_lovart_original_sha256": lovart_hash,
        "same_stage_comfyart_paid_original_sha256": paid_hash,
        "same_stage_comparison_crops_xyxy": STAGE_CROPS,
        "paid_replay_source_sha256": source_hash, "baseline_mobile_sha256": baseline_hash,
        "candidate_mobile_sha256": candidate_hash, "paid_reference_crop_xyxy": CROP,
        "ink_angle_degrees": 22, "label_origin_on_source": ORIGIN,
        "rotated_text_windows_xyxy": LABEL_BOUNDS,
        "ink_detection": "blue minus red >=16 and BT.709 Y-prime <145 inside each frozen region",
        "mobile_frame_pixels": list(after.size), "before_image_xywh": before_placement,
        "after_image_xywh": after_placement, "measurements": results,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
