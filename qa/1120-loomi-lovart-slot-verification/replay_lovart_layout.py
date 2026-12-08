"""Reconstruct Lovart's documented sticker placement from archived source PNGs."""
import argparse
from hashlib import sha256
import json
from math import ceil
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


FONTS = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
ASSETS = {
    "master": ("result-02.png", "1a6e6ecab7ee07d53c3e9cf668d0f9c0d9e45546c9b06e63e64ac4dc82241c15", (1080, 1920), "RGB"),
    "background": ("result-03.png", "28bab383ce7bd3a1d60824585fba1680c46c71f13c851439cd31a861f9dd3edb", (1080, 1920), "RGB"),
    "top": ("result-04.png", "c270f3241f69347f6bc9e875f7d4e6993111ac15850e724c3ed64a7d4dff25df", (2048, 688), "RGBA"),
    "bottom": ("result-05.png", "43d5c096491d2638b904e05de4dabafdbea2d779fa68a542be7bca6f5f09431f", (2048, 688), "RGBA"),
    "side": ("result-06.png", "69fe37487934fb7e29b372b8187d2d430e2f2be5fa36645e6206749b1aac8207", (1024, 2048), "RGBA"),
}
# Each tuple is the slot stated in the Lovart chat, on a 1080x1920 canvas.
SLOTS = {"top": (229, 292, 622, 183), "bottom": (95, 1614, 890, 305), "side": (794, 506, 180, 407)}
CTA_REGION = (195, 1180, 888, 1354)
PANE_BG = "#f4efea"
INK = "#292331"
OVERLAY = "#202630"
RIGHT_RAIL = 16


def open_verified(path, expected_hash, expected_size, mode):
    assert sha256(path.read_bytes()).hexdigest() == expected_hash, path.name
    with Image.open(path) as image:
        assert (image.size, image.mode, image.format) == (expected_size, mode, "PNG"), path.name
        return image.copy()


def centered_contain(image, box):
    x, y, width, height = box
    scale = min(width / image.width, height / image.height)
    size = (round(image.width * scale), round(image.height * scale))
    resized = image.resize(size, Image.Resampling.LANCZOS)
    return resized, (x + (width - size[0]) // 2, y + (height - size[1]) // 2)


def layout(layers):
    canvas = layers["background"].convert("RGBA")
    planes = {}
    fitted = {}
    for role in ("top", "bottom", "side"):
        resized, (x, y) = centered_contain(layers[role], SLOTS[role])
        independent = Image.new("RGBA", canvas.size)
        independent.alpha_composite(resized, dest=(x, y))
        canvas.alpha_composite(independent)
        planes[role] = independent
        fitted[role] = (x, y, resized.width, resized.height)
    return canvas, planes, fitted


def transformed_roi(region, sticker, fitted, scale):
    x, y, width, height = fitted
    l, t, r, b = region
    return tuple(round(value * scale) for value in (
        x + l * width / sticker.width,
        y + t * height / sticker.height,
        x + r * width / sticker.width,
        y + b * height / sticker.height,
    ))


def measure(canvas, planes, fitted, side, width):
    scale = width / canvas.width
    size = (width, round(canvas.height * scale))
    cutoff = ceil(size[1] * .8)
    right = size[0] - RIGHT_RAIL
    visible = canvas.resize(size, Image.Resampling.LANCZOS).convert("RGB")
    side_view = planes["side"].resize(size, Image.Resampling.LANCZOS)
    roi = transformed_roi(CTA_REGION, side, fitted["side"], scale)
    channels = np.moveaxis(np.asarray(side_view.crop(roi)), -1, 0)
    red, green, blue, alpha = channels
    yy, xx = np.nonzero((red >= 226) & (green >= 178) & (blue >= 90) & (alpha >= 128))
    assert len(yy) > 20
    x = xx + roi[0]
    y = yy + roi[1]
    footer_alpha = np.asarray(planes["bottom"].resize(size, Image.Resampling.LANCZOS).getchannel("A"))
    footer_y, footer_x = np.nonzero(footer_alpha >= 128)
    assert len(footer_y) > 20
    draw = ImageDraw.Draw(visible)
    draw.rectangle((right, 0, width - 1, size[1] - 1), fill=OVERLAY)
    draw.rectangle((0, cutoff, width - 1, size[1] - 1), fill=OVERLAY)
    return visible, {
        "viewport": size,
        "occlusion": {"right_begins_at": right, "lower_begins_at": cutoff},
        "cta": {
            "roi": roi,
            "mark_pixels": int(len(y)),
            "occluded_pixels": int(((x >= right) | (y >= cutoff)).sum()),
            "mark_height_pixels": int(y.max() - y.min() + 1),
            "right_clearance_pixels": int(right - x.max() - 1),
        },
        "footer_alpha128": {
            "pixels": int(len(footer_y)),
            "occluded_pixels": int(((footer_x >= right) | (footer_y >= cutoff)).sum()),
        },
    }


def make_preview(master, composite, measured, path):
    gap = 22
    labels = ("Lovart 确认母版", "按 Lovart 建议槽位重组", "320 px 遮挡模拟", "390 px 遮挡模拟")
    views = [master.resize((320, 569), Image.Resampling.LANCZOS),
             composite.resize((320, 569), Image.Resampling.LANCZOS).convert("RGB"),
             measured[320][0], measured[390][0]]
    page = Image.new("RGB", (sum(view.width for view in views) + gap * 5, max(view.height for view in views) + 154), PANE_BG)
    draw = ImageDraw.Draw(page)
    heading = ImageFont.truetype(FONTS, 30)
    label = ImageFont.truetype(FONTS, 19)
    small = ImageFont.truetype(FONTS, 17)
    draw.text((gap, 18), "Loomi · Lovart 末轮素材在线核对", font=heading, fill=INK)
    draw.text((gap, 63), "重组用原始背景和三张透明贴片，按末轮坐标等比居中。遮挡为固定测试条件。", font=small, fill=INK)
    x = gap
    for title, view in zip(labels, views, strict=True):
        draw.text((x, 102), title, font=label, fill=INK)
        page.paste(view, (x, 132))
        x += view.width + gap
    page.save(path, quality=92, optimize=True)


parser = argparse.ArgumentParser()
parser.add_argument("archive", type=Path)
parser.add_argument("table", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
table = json.loads(args.table.read_text())
assert table["project_url"] == "https://www.lovart.ai/canvas?projectId=2vok1gsgf9xc"
assert len(table["rows"]) == 7
assert "确认母版" in table["rows"][5][3]
for role, index in (("top", 2), ("bottom", 3), ("side", 4)):
    coordinates = ",".join(str(value) for value in SLOTS[role])
    assert coordinates in table["rows"][index][3], (role, coordinates)
layers = {role: open_verified(args.archive / filename, expected_hash, size, mode)
          for role, (filename, expected_hash, size, mode) in ASSETS.items()}
composite, planes, fitted = layout(layers)
measured = {width: measure(composite, planes, fitted, layers["side"], width) for width in (320, 390)}
args.output.mkdir(parents=True, exist_ok=True)
make_preview(layers["master"], composite, measured, args.output / "lovart-archived-sticker-placement.jpg")
receipt = {
    "project_url": table["project_url"],
    "observed_delivery_rows": len(table["rows"]) - 1,
    "scope": "Archived Lovart assets reconstructed from its printed slots. Original master retained as its own stage.",
    "slots_xywh": SLOTS,
    "fitted_xywh": fitted,
    "background_pixels": composite.size,
    "source_hashes": {name: spec[1] for name, spec in ASSETS.items()},
    "render_pixel_sha256": sha256(composite.tobytes()).hexdigest(),
    "viewport_masks": {width: result for width, (_, result) in measured.items()},
    "new_supplier_calls": 0,
}
(args.output / "placement-receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n")
