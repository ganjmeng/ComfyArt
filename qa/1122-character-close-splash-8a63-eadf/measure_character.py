"""Compare the exact paid splash, native baseline, and character-first native crop."""

import argparse
from hashlib import sha256
import json
from math import dist
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


SIZE = (1080, 1920)
RAW_SIZE = (1088, 1920)
LOVART_SHA = "7cfc0435a623c07d5f8454c230c284c192d3cf048e2fb939bbf8923597b448fc"
RAW_SHA = "3dc02f56a6c80794ae3fc4732f70fc873b5860692313c0e61b72c0256aac89b2"
BASE_SHA = "1529a2c140feb533e2d7bd761b1000d793bddd14674a9f86d52d53a817a5b5d9"
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
PHONE_WIDTH = 390
RAW_EYES = ((557, 872), (592, 868))
LEFT_EYES = ((584, 634), (633, 658))
BASE_CHEEKS = (
    ((551, 880), (561, 881), (570, 888), (567, 899), (557, 897), (552, 889)),
    ((581, 876), (595, 876), (598, 888), (593, 903), (581, 905), (576, 891)),
)
LEFT_CHEEKS = (
    ((555, 651), (568, 651), (584, 661), (578, 687), (558, 682), (552, 664)),
    ((615, 670), (637, 667), (645, 677), (627, 694), (612, 689)),
)
HEAD = (522, 797, 665, 948)
SWORD = {"tip": (128, 439), "hilt": (438, 842)}
BOOT_TIPS = ((241, 1746), (862, 1811))
LIGHT_REGIONS = {
    "top_right_arch_near_title": (889, 103, 1037, 310),
    "left_wall_beside_character": (40, 1060, 155, 1340),
    "bottom_left_floor_band": (35, 1720, 150, 1870),
}


def load(path, expected, size):
    assert sha256(path.read_bytes()).hexdigest() == expected, path
    with Image.open(path) as image:
        assert image.size == size and image.format == "PNG"
        return image.convert("RGBA")


def label(draw, xy, words, size=17, color="#28233b"):
    draw.text(xy, words, font=ImageFont.truetype(FONT, size, index=2), fill=color)


def placement(crop):
    x, y, r, b = crop
    uniform = SIZE[0] / (r - x)
    assert uniform == SIZE[1] / (b - y)

    def project(point):
        a, c = point
        return (round((a-x)*uniform, 3), round((c-y)*uniform, 3))

    def contains(point):
        a, c = point
        return x <= a < r and y <= c < b

    eyes = [project(point) for point in RAW_EYES]
    face = (*project(HEAD[:2]), *project(HEAD[2:]))
    guard = project(SWORD["hilt"])
    lead = (x - SWORD["tip"][0]) / (SWORD["hilt"][0] - SWORD["tip"][0])
    entry = (x, SWORD["tip"][1] + lead * (SWORD["hilt"][1] - SWORD["tip"][1]))
    return {
        "source_crop_xyxy": crop,
        "scale": round(uniform, 6),
        "retained_raw_image_area_percent": round((r-x)*(b-y)*100 / (RAW_SIZE[0]*RAW_SIZE[1]), 3),
        "eyes_on_artboard_xy": eyes,
        "eyes_midpoint_y": round(sum(y for x, y in eyes) / 2, 3),
        "eye_distance_at_390": round(dist(*eyes)*PHONE_WIDTH/SIZE[0], 3),
        "head_bbox_on_artboard_xyxy": face,
        "whole_annotated_head_inside": contains(HEAD[:2]) and contains(HEAD[2:]),
        "original_blade_tip_inside": contains(SWORD["tip"]),
        "hilt_inside": contains(SWORD["hilt"]),
        "hilt_xy": guard,
        "blade_axis_left_entry_xy": project(entry) if 0 < lead < 1 and contains(entry) else None,
        "blade_axis_remaining_percent_approx": round((1-max(0, min(1, lead)))*100, 2),
        "boot_tip_inside": [contains(point) for point in BOOT_TIPS],
    }


def background(image):
    result = {}
    for key, box in LIGHT_REGIONS.items():
        area = np.asarray(image.crop(box).convert("RGB"), dtype=float)
        y = area @ np.array([.2126, .7152, .0722])
        result[key] = np.round(np.percentile(y, [50, 90]), 2).tolist()
    return result


def cheek_luma(image, polygons):
    mask = Image.new("1", SIZE)
    for polygon in polygons:
        ImageDraw.Draw(mask).polygon(polygon, fill=1)
    rgb = np.asarray(image.convert("RGB"), dtype=float)[np.asarray(mask)]
    luma = rgb @ np.array([.2126, .7152, .0722])
    return {"polygons_xy": polygons, "pixel_count": luma.size,
            "p50_p90": np.round(np.percentile(luma, [50, 90]), 2).tolist()}


def display(sheet, image, xy, dimensions):
    scaled = image.resize(dimensions, Image.Resampling.LANCZOS)
    sheet.paste(scaled, xy, scaled.getchannel("A"))


def make_comparison(images, measured, output):
    width = 1215
    sheet = Image.new("RGB", (width, 797), "#f2eef6")
    draw = ImageDraw.Draw(sheet)
    header = ["Lovart · 同案实付开屏", "ComfyArt · 原生完整基线", "ComfyArt · 角色近景试排"]
    descriptors = [
        "投影眼距 19.70 px · 历史真图",
        f"投影眼距 {measured[0]['eye_distance_at_390']:.2f} px · 剑尖与双靴完整",
        f"投影眼距 {measured[1]['eye_distance_at_390']:.2f} px · 原剑尖和靴尖出画",
    ]
    dims = (390, round(SIZE[1]*PHONE_WIDTH/SIZE[0]))
    for i, (name, caption, asset) in enumerate(zip(header, descriptors, images, strict=True)):
        x = 12 + 402*i
        label(draw, (x, 10), name, 21)
        display(sheet, asset, (x, 49), dims)
        label(draw, (x, 751), caption, 16)
    label(draw, (12, 778), "各自宽 390 px。两个 ComfyArt 版本共用同一实付开屏，文案始终为两层可编辑原文。", 12)
    sheet.save(output, quality=92, optimize=True)


def make_crop_map(raw, crop, output):
    sheet = Image.new("RGB", (746, 650), "#f2eef6")
    draw = ImageDraw.Draw(sheet)
    label(draw, (17, 12), "HiDream 实付源 · 取景与缺失边界", 24)
    x0, y0, w, h = (24, 61, 322, 568)
    display(sheet, raw, (x0, y0), (w, h))

    def pos(x, y):
        return (x0+round(x*w/RAW_SIZE[0]), y0+round(y*h/RAW_SIZE[1]))

    # The only annotations are on this evidence sheet, not on the native exported artwork.
    draw.rectangle((*pos(*crop[:2]), *pos(*crop[2:])), outline="#ffcf72", width=3)
    draw.line([pos(*SWORD["tip"]), pos(*SWORD["hilt"])], fill="#d187f5", width=2)
    for point, color in [(SWORD["tip"], "#e9a9ff"), (SWORD["hilt"], "#79d1ca"),
                         *((point, "#ff976d") for point in BOOT_TIPS), *((point, "#79d1ca") for point in RAW_EYES)]:
        x, y = pos(*point)
        draw.ellipse((x-4, y-4, x+4, y+4), outline=color, width=2)
    label(draw, (377, 93), f"裁片 {crop[2]-crop[0]}×{crop[3]-crop[1]}", 22)
    label(draw, (377, 125), "等比放入 1080×1920 开屏", 18)
    label(draw, (377, 218), "紫线为原剑身近似轴", 17)
    label(draw, (377, 250), "绿圈标眼中心和仍可见护手", 17)
    label(draw, (377, 282), "橙圈标记被裁掉的两只靴尖", 17)
    label(draw, (377, 405), "上部圣殿天顶和部分右侧拱廊出画", 17)
    label(draw, (377, 437), "中部拱廊与原有光色保留在同一裁片", 17)
    sheet.save(output, quality=92, optimize=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("left", "raw", "baseline", "candidate", "native_receipt", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    report = json.loads(args.native_receipt.read_text())
    crop = tuple(report["native_close_crop_raw_xyxy"])
    left = load(args.left, LOVART_SHA, SIZE)
    raw = load(args.raw, RAW_SHA, RAW_SIZE)
    before = load(args.baseline, BASE_SHA, SIZE)
    after = load(args.candidate, report["close_crop_export_sha256"], SIZE)
    full = placement((4, 0, 1084, 1920))
    close = placement(crop)
    assert close["whole_annotated_head_inside"] and close["hilt_inside"]
    assert not close["original_blade_tip_inside"] and not any(close["boot_tip_inside"])
    assert full["whole_annotated_head_inside"] and full["hilt_inside"] and all(full["boot_tip_inside"])
    args.output.mkdir(exist_ok=False)
    make_comparison((left, before, after),(full, close),args.output/"character-first-splash-comparison.jpg")
    make_crop_map(raw,crop,args.output/"paid-source-crop-boundary.jpg")
    x, y, right, _ = crop
    scale = SIZE[0] / (right - x)
    close_cheeks = tuple(tuple((round((px+4-x)*scale), round((py-y)*scale))
                               for px, py in polygon) for polygon in BASE_CHEEKS)
    review = {
        "image_scope": "frozen same-brief portrait splash, fixed A white/gold/violet shrine, independent native crop",
        "provider_calls": 0, "new_spend_usd": "0",
        "lovart": {"eye_points_xy": LEFT_EYES, "eye_distance_at_390": round(dist(*LEFT_EYES)*PHONE_WIDTH/SIZE[0],3)},
        "comfyart_native_baseline": full, "comfyart_native_close_crop": close,
        "manual_raw_landmarks": {"eye_points": RAW_EYES, "head_bbox_xyxy": HEAD, "sword": SWORD, "boot_tips": BOOT_TIPS},
        "actual_title_layer_ink": report["viewport_ink"],
        "cheek_luma_encoded_bt709": {"lovart": cheek_luma(left, LEFT_CHEEKS),
            "baseline": cheek_luma(before, BASE_CHEEKS), "crop": cheek_luma(after, close_cheeks)},
        "background_luma_encoded_bt709": {
            "regions_xyxy": LIGHT_REGIONS, "baseline": background(before), "crop": background(after),
        },
        "source_sha256": RAW_SHA, "lovart_sha256": LOVART_SHA,
        "baseline_sha256": BASE_SHA,"crop_sha256": report["close_crop_export_sha256"],
    }
    (args.output/"splash-character-geometry.json").write_text(json.dumps(review,ensure_ascii=False,indent=2)+"\n")


if __name__ == "__main__":
    main()
