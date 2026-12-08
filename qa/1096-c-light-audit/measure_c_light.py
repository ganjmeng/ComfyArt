"""Measure and compare the fixed source-backed Morning Isle direction C."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

LOVART_SHA = "43a16eb69de0bafd7f24553b6b5eb79cee3b005951e00fd4bdfeee729ef7e035"
NATIVE_SHA = "da51224db2db5031a4f609e4f6cea9d99799f4690a2290942cdd195734e19302"
REF = {"panel": (0, 1383, 1344, 1965), "sky": (1090, 1393, 1327, 1458), "water": (1060, 1704, 1328, 1818)}
RIGHT = {"panel": (0, 1568, 1568, 2352), "sky": (1250, 1582, 1528, 1631), "water": (1120, 2220, 1520, 2330)}


def source(path, size, expected=None):
    signature = sha256(path.read_bytes()).hexdigest()
    if expected:
        assert signature == expected
    with Image.open(path) as image:
        assert image.size == size and image.format == "PNG"
        return image.convert("RGB"), signature


def metrics(image, region):
    rgb = np.asarray(image.crop(region), dtype=float)
    y = rgb @ np.array([0.2126, 0.7152, 0.0722])
    warmth = rgb[:, :, 0] - rgb[:, :, 2]
    gradients = np.concatenate([np.abs(np.diff(y, axis=i)).ravel() for i in (0, 1)])
    return {
        "region_xyxy": region,
        "encoded_y_prime_p50_p90": np.round(np.percentile(y, [50, 90]), 2).tolist(),
        "r_minus_b_p50_p90": np.round(np.percentile(warmth, [50, 90]), 2).tolist(),
        "mean_adjacent_luma_difference": round(float(np.mean(gradients)), 3),
        "highlight_fraction_y_over_220": round(float(np.mean(y > 220)), 4),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lovart", type=Path)
    parser.add_argument("base", type=Path)
    parser.add_argument("warm", type=Path)
    parser.add_argument("review", type=Path)
    options = parser.parse_args()
    images = [source(options.lovart, (1344, 2016), LOVART_SHA), source(options.base, (1568, 2352), NATIVE_SHA),
              source(options.warm, (1568, 2352))]
    board = Image.new("RGB", (1344, 316), "#f4f2ec")
    draw = ImageDraw.Draw(board)
    font_file = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    title = ImageFont.truetype(font_file, 19, index=2)
    small = ImageFont.truetype(font_file, 15, index=2)
    labels = ["Lovart 实付方向 C", "ComfyArt 实付源原生方向 C", "ComfyArt 可撤光影试排"]
    evidence = {"method": "Manual corresponding scene ROIs; BT.709 Y-prime using sRGB 0–255 code values."}
    for i, ((rgb, signature), regions, name) in enumerate(zip(images, (REF, RIGHT, RIGHT), labels, strict=True)):
        measure = {key: metrics(rgb, regions[key]) for key in ("sky", "water")}
        x = 12 + 444 * i
        draw.text((x, 9), name, font=title, fill="#242636")
        panel = ImageOps.contain(rgb.crop(regions["panel"]), (430, 230), Image.Resampling.LANCZOS)
        board.paste(panel, (x, 40 + (230 - panel.height) // 2))
        water = measure["water"]
        draw.text((x, 278), f"水面 Y′ P90 {water['encoded_y_prime_p50_p90'][1]:.1f} · R−B P90 {water['r_minus_b_p50_p90'][1]:.1f}", font=small, fill="#41434a")
        evidence[name] = {"sha256": signature, **measure}
    board.save(options.review, quality=93, optimize=True)
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
