"""Audit exact, contiguous 4:1 crops of the frozen paid Alex Chen direction C."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from PIL import Image


PAID_SHA = "f1095f429fe8cb6c50491c74c309b4c79dc2cc3a1be609391caeb77b129e5c73"
LOVART_SHA = "78faeb4bb001ec53ae618367b5c134ddf27dc2206533fe730091fb7551a48f01"
PAID_PANEL = (108, 1030, 1940, 1358)
LOVART_PANEL = (73, 1047, 2027, 1499)
PORTRAIT = (1814, 1051, 1915, 1154)
COPY = ((1138, 1162, 1809, 1198), (1207, 1208, 1810, 1247))
AVATAR_SAFE = (1, 150, 485, 395)
AVATAR_ELLIPSE = (24, 160, 404, 540)
STRESS_X = (126, 1458)
RENDER_SIZE = (1584, 396)
AVATAR_WIDTH, AVATAR_HEIGHT = RENDER_SIZE


def load(path, expected):
    assert sha256(path.read_bytes()).hexdigest() == expected
    with Image.open(path) as image:
        assert image.size == (2048, 1536) and image.format == "PNG"
        return image.convert("RGB")


def outline_ink(image):
    points = []
    sizes = []
    for box in COPY:
        pix = np.asarray(image.crop(box), dtype=np.int16)
        minimum = np.min(pix, axis=-1)
        maximum = np.max(pix, axis=-1)
        yy, xx = np.nonzero((minimum >= 135) & (maximum - minimum <= 65))
        assert len(xx) > 1300
        points.append((xx + box[0] + 0.5, yy + box[1] + 0.5))
        sizes.append(len(xx))
    return np.concatenate([x for x, y in points]), np.concatenate([y for x, y in points]), sizes


def count_interval(start, stop):
    return max(0, stop - start + 1)


def ranges_without_portrait(start, stop, y, width, height, portrait):
    px0, py0, px1, py1 = portrait
    if y + height <= py0 or y >= py1:
        return [(start, stop)]
    return [(start, min(stop, px0 - width)), (max(start, px1), stop)]


def avatar_overlap(crop, points):
    x, y, x1, y1 = crop
    transform_x = (points[0] - x) * AVATAR_WIDTH / (x1 - x)
    transform_y = (points[1] - y) * AVATAR_HEIGHT / (y1 - y)
    a, b, c, d = AVATAR_ELLIPSE
    circle = ((transform_x - (a + c) / 2) / ((c - a) / 2)) ** 2 + (
        (transform_y - (b + d) / 2) / ((d - b) / 2)
    ) ** 2 <= 1
    a, b, c, d = AVATAR_SAFE
    reserved = (transform_x >= a) & (transform_x < c) & (transform_y >= b) & (transform_y < d)
    return int(np.count_nonzero(circle)), int(np.count_nonzero(reserved))


def bound_from_ink(points):
    return [
        int(np.floor(points[0].min())),
        int(np.floor(points[1].min())),
        int(np.ceil(points[0].max())),
        int(np.ceil(points[1].max())),
    ]


def solve(panel, copy, portrait, points):
    panel_x, panel_y, panel_r, panel_b = panel
    copy_x, copy_y, copy_r, copy_b = copy
    possible = portrait_free = portrait_free_mobile = rectangle_safe = circle_safe = 0
    best = None
    best_margin = None
    best_unsafe = None
    avatar_mobile_x = STRESS_X[0]
    for height in range(copy_b - copy_y, min(panel_b - panel_y, (panel_r - panel_x) // 4) + 1):
        width = height * 4
        start = max(panel_x, copy_r - width)
        stop = min(panel_r - width, copy_x)
        if start > stop:
            continue
        visible_start = copy_r - (STRESS_X[1] * width // AVATAR_WIDTH)
        visible_stop = copy_x - ((avatar_mobile_x * width + AVATAR_WIDTH - 1) // AVATAR_WIDTH)
        for y in range(max(panel_y, copy_b - height), min(copy_y, panel_b - height) + 1):
            possible += count_interval(start, stop)
            ranges = ranges_without_portrait(start, stop, y, width, height, portrait)
            for lo, hi in ranges:
                span = count_interval(lo, hi)
                portrait_free += span
                if span and (best_unsafe is None or width > best_unsafe[1]):
                    best_unsafe = ((hi, y, hi + width, y + height), width)
                if not span:
                    continue
                clear_lo, clear_hi = max(lo, visible_start), min(hi, visible_stop)
                portrait_free_mobile += count_interval(clear_lo, clear_hi)
                for x in range(clear_lo, clear_hi + 1):
                    crop = (x, y, x + width, y + height)
                    ellipse, reserved = avatar_overlap(crop, points)
                    rectangle_safe += reserved == 0
                    circle_safe += ellipse == 0
                    mobile_margin = min(copy_x - x - width * STRESS_X[0] / AVATAR_WIDTH,
                                        x + width * STRESS_X[1] / AVATAR_WIDTH - copy_r)
                    score = (ellipse, reserved, -mobile_margin, -width, x, y)
                    if best is None or score < best[0]:
                        best = (score, crop)
                    margin_score = (-mobile_margin, ellipse, reserved, -width, x, y)
                    if best_margin is None or margin_score < best_margin[0]:
                        best_margin = (margin_score, crop)
    return {
        "exact_4_1_preserving_both_copy_lines": possible,
        "also_wholly_excludes_portrait": portrait_free,
        "also_keeps_copy_after_centered_mobile_crop": portrait_free_mobile,
        "also_no_ink_inside_prior_rectangular_avatar_safe_area": rectangle_safe,
        "also_no_ink_inside_prior_simulated_avatar": circle_safe,
        "largest_portrait_free_crop_before_mobile": best_unsafe[0] if best_unsafe else None,
        "best_portrait_free_mobile_crop": best[1] if best else None,
        "best_mobile_copy_in_ellipse_pixels": best[0][0] if best else None,
        "best_mobile_copy_in_reserved_pixels": best[0][1] if best else None,
        "best_mobile_min_copy_margin_source_pixels": round(-best[0][2], 3) if best else None,
        "max_margin_portrait_free_mobile_crop": best_margin[1] if best_margin else None,
        "max_margin_projected_320px": round(-best_margin[0][0] * 320 * AVATAR_WIDTH / (
            (best_margin[1][2] - best_margin[1][0]) * (STRESS_X[1] - STRESS_X[0])), 3) if best_margin else None,
        "max_margin_copy_in_reserved_pixels": best_margin[0][2] if best_margin else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paid", type=Path)
    parser.add_argument("lovart", type=Path)
    options = parser.parse_args()
    right = load(options.paid, PAID_SHA)
    load(options.lovart, LOVART_SHA)
    x, y, ink_counts = outline_ink(right)
    points = (x, y)
    conservative_copy = [min(b[0] for b in COPY), min(b[1] for b in COPY),
                         max(b[2] for b in COPY), max(b[3] for b in COPY)]
    tight_copy = bound_from_ink(points)
    result = {
        "scope": "same pre-selection, genuine first direction boards; scan covers integer crops fully inside marked right C background",
        "answers": ["A", "A", "A"],
        "references": 0,
        "right_direction_selected": False,
        "paid_sha256": PAID_SHA,
        "lovart_sha256": LOVART_SHA,
        "paid_c_panel_xyxy": PAID_PANEL,
        "lovart_c_panel_xyxy": LOVART_PANEL,
        "paid_measured_safe_interior_ratio": round((PAID_PANEL[2] - PAID_PANEL[0]) / (PAID_PANEL[3] - PAID_PANEL[1]), 3),
        "lovart_measured_safe_interior_ratio": round((LOVART_PANEL[2] - LOVART_PANEL[0]) / (LOVART_PANEL[3] - LOVART_PANEL[1]), 3),
        "paid_c_portrait_bounds": PORTRAIT,
        "paid_c_conservative_copy_line_boxes": COPY,
        "paid_c_near_white_core_copy_bounds": tight_copy,
        "paid_c_near_white_core_copy_counts": ink_counts,
        "avatar_stress_original_frame": RENDER_SIZE,
        "centered_mobile_crop_x_on_frame": STRESS_X,
        "avatar_reserved_box_on_frame": AVATAR_SAFE,
        "avatar_simulated_ellipse_on_frame": AVATAR_ELLIPSE,
        "conservative": solve(PAID_PANEL, conservative_copy, PORTRAIT, points),
        "tight_core_glyphs_and_portrait_box_inset_2px": solve(
            PAID_PANEL, tight_copy, (PORTRAIT[0] + 2, PORTRAIT[1] + 2, PORTRAIT[2] - 2, PORTRAIT[3] - 2), points
        ),
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
