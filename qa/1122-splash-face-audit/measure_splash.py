"""Measure fixed, manually annotated landmarks on the archived paid portraits."""

import argparse
from hashlib import sha256
import json
from math import dist
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

WIDTH = 1080
SIZE = (WIDTH, 1920)
PHONE_WIDTH = 390
FACE = {
    "lovart": {
        "eyes": ((584, 634), (633, 658)),
        "cheeks": [[(555, 651), (568, 651), (584, 661), (578, 687), (558, 682), (552, 664)],
                   [(615, 670), (637, 667), (645, 677), (627, 694), (612, 689)]],
    },
    "comfy": {
        "eyes": ((553, 872), (588, 868)),
        "cheeks": [[(551, 880), (561, 881), (570, 888), (567, 899), (557, 897), (552, 889)],
                   [(581, 876), (595, 876), (598, 888), (593, 903), (581, 905), (576, 891)]],
    },
}
SUBJECT_WITH_SWORD_AND_BOOTS = (124, 436, 968, 1818)
AVAILABLE_BELOW_NATIVE_COPY = (24, 338, 1056, 1896)
LOVART_SHA = "7cfc0435a623c07d5f8454c230c284c192d3cf048e2fb939bbf8923597b448fc"
NATIVE_SHA = "1529a2c140feb533e2d7bd761b1000d793bddd14674a9f86d52d53a817a5b5d9"


def measure(path, region, expected=None):
    signature = sha256(path.read_bytes()).hexdigest()
    if expected:
        assert signature == expected
    with Image.open(path) as image:
        assert image.size == SIZE
        values = np.asarray(image.convert("RGB"), dtype=float)
    mask = Image.new("1", SIZE)
    draw = ImageDraw.Draw(mask)
    for polygon in region["cheeks"]:
        draw.polygon(polygon, fill=1)
    luma = values[np.asarray(mask, dtype=bool)] @ np.array([0.2126, 0.7152, 0.0722])
    separation = dist(*region["eyes"])
    return {
        "sha256": signature,
        "eye_centers_xy": region["eyes"],
        "eye_midpoint_y": sum(y for _, y in region["eyes"]) / 2,
        "inter_eye_px_original": round(separation, 3),
        "inter_eye_px_projection_at_390": round(separation * PHONE_WIDTH / WIDTH, 3),
        "cheek_polygons_xy": region["cheeks"],
        "cheek_sample_pixels": len(luma),
        "cheek_encoded_y_prime_p10_p50_p90": np.round(np.percentile(luma, [10, 50, 90]), 2).tolist(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lovart", type=Path)
    parser.add_argument("native", type=Path)
    parser.add_argument("local_fill", type=Path, nargs="?")
    args = parser.parse_args()
    left = measure(args.lovart, FACE["lovart"], LOVART_SHA)
    right = measure(args.native, FACE["comfy"], NATIVE_SHA)
    bx, by, br, bb = SUBJECT_WITH_SWORD_AND_BOOTS
    ax, ay, ar, ab = AVAILABLE_BELOW_NATIVE_COPY
    scale = min((ar - ax) / (br - bx), (ab - ay) / (bb - by))
    proof = {
        "canvas_pixels": SIZE, "phone_projection_width": PHONE_WIDTH,
        "luminance_metric": "BT.709 Y-prime on sRGB code values, 0–255; hand-annotated cheek areas",
        "lovart_paid_splash": left, "comfyart_native_baseline": right,
        "fit_without_removing_the_sword_tip_or_boots": {
            "manual_subject_including_sword_and_boots_xyxy": SUBJECT_WITH_SWORD_AND_BOOTS,
            "evaluation_area_below_title_xyxy": AVAILABLE_BELOW_NATIVE_COPY,
            "maximum_uniform_scale": round(scale, 4),
            "max_comfyart_inter_eye_px_at_390": round(right["inter_eye_px_projection_at_390"] * scale, 3),
            "scale_to_match_lovart_inter_eye_span": round(left["inter_eye_px_original"] / right["inter_eye_px_original"], 4),
        },
    }
    if args.local_fill:
        proof["comfyart_local_fill"] = measure(args.local_fill, FACE["comfy"])
    print(json.dumps(proof, ensure_ascii=False, indent=2) + "\n", end="")


if __name__ == "__main__":
    main()
