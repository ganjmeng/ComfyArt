"""Measure and display a native local SONA proof against fixed original exports."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


LOVART_SHA = "179fa49207df01220307e4260ef7dd30a6f2f19fbaa2a4b3a77a298b0b4d7afe"
BEFORE_SHA = "daf15e911e4ca89c1691044e6e8122c0ed43e99e5ce7bfa3de5cde9b9a6b1dd8"
STRIP_SHA = "9a82184b917f7b19bfdf7ce022491eaf981e007085551a069baa5373fadc950e"
ALLOWED = (1168, 404, 1252, 516)
PRODUCT = (808, 228, 1060, 522)
TAIL = (1238, 448, 1252, 476)
LOVART_BOARD = (640, 360, 1920, 1080)


def load(path, size, digest=None):
    actual = sha256(path.read_bytes()).hexdigest()
    if digest is not None and actual != digest:
        raise ValueError(f"{path.name} does not match the frozen SHA-256")
    with Image.open(path) as source:
        if source.size != size:
            raise ValueError(f"{path.name} does not have pixels {size}")
        return source.convert("RGBA"), actual


def region(array, bounds):
    x0, y0, x1, y1 = bounds
    return array[y0:y1, x0:x1]


def luma(image):
    return np.asarray(image)[:, :, :3] @ [0.2126, 0.7152, 0.0722]


def numbers(values):
    return {f"p{p}": round(float(np.percentile(values, p)), 2) for p in (10, 50, 90, 99)}


def comparison_metrics(before, after):
    prior = np.asarray(before)
    trial = np.asarray(after)
    changed = np.any(prior != trial, axis=2)
    if not changed.any():
        raise ValueError("The candidate is identical to the baseline")
    yy, xx = np.nonzero(changed)
    x0, y0, x1, y1 = ALLOWED
    outside = changed.copy()
    outside[y0:y1, x0:x1] = False
    product_changed = int(np.count_nonzero(region(changed, PRODUCT)))

    before_y, after_y = luma(before), luma(after)
    xa, ya, xb, yb = TAIL
    sample_top, sample_bottom = (386, 402), (518, 534)
    over = np.median(before_y[sample_top[0]:sample_top[1], xa:xb], axis=0)
    under = np.median(before_y[sample_bottom[0]:sample_bottom[1], xa:xb], axis=0)
    midpoint_top = (sum(sample_top) - 1) / 2
    midpoint_bottom = (sum(sample_bottom) - 1) / 2
    weight = (np.arange(ya, yb) - midpoint_top) / (midpoint_bottom - midpoint_top)
    floor = over[None, :] + weight[:, None] * (under - over)[None, :]
    old = numbers(floor - before_y[ya:yb, xa:xb])
    new = numbers(floor - after_y[ya:yb, xa:xb])
    correction = region(after_y - before_y, ALLOWED)
    step_x = np.abs(np.diff(correction, axis=1))
    step_y = np.abs(np.diff(correction, axis=0))
    # The approved patch ends at the existing photo card edge. The paper
    # outside that edge is deliberately tested separately by exact equality.
    return {
        "approved_edit_bounds": ALLOWED,
        "actual_difference_bounds": [int(xx.min()), int(yy.min()), int(xx.max()) + 1, int(yy.max()) + 1],
        "changed_rgba_pixels": int(changed.sum()),
        "outside_edit_changed_rgba_pixels": int(outside.sum()),
        "product_bounds": PRODUCT,
        "product_changed_rgba_pixels": product_changed,
        "tail_bounds": TAIL,
        "ambient_sample_rows": [sample_top, sample_bottom],
        "floor_minus_tail_luma_before": old,
        "floor_minus_tail_luma_after": new,
        "tail_deficit_reduction_p50": round(old["p50"] - new["p50"], 2),
        "positive_luma_lift_in_patch": numbers(correction),
        "correction_step_x": numbers(step_x),
        "correction_step_y": numbers(step_y),
        "candidate_screen_pass": bool(not outside.any() and not product_changed
                                       and old["p50"] - new["p50"] >= 8 and 5 <= new["p50"] <= 17),
    }


def panel_sheet(items, outfile, panel_size, columns, description=None):
    panel_w, panel_h = panel_size
    margin, band = 10, 38
    rows = (len(items) + columns - 1) // columns
    canvas = Image.new("RGB", (columns * (panel_w + margin) + margin,
                               rows * (panel_h + band + margin) + margin + (32 if description else 0)),
                       "#e9e8e4")
    pen = ImageDraw.Draw(canvas)
    label_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 18)
    foot_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
    for idx, (label, image) in enumerate(items):
        x = margin + (idx % columns) * (panel_w + margin)
        y = margin + (idx // columns) * (panel_h + band + margin)
        pen.text((x + 4, y + 7), label, fill="#242421", font=label_font)
        canvas.paste(image.convert("RGB").resize(panel_size, Image.Resampling.LANCZOS), (x, y + band))
    if description:
        pen.text((margin + 4, canvas.height - 26), description, fill="#33332f", font=foot_font)
    canvas.save(outfile, quality=95, subsampling=0, optimize=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lovart", type=Path)
    parser.add_argument("before", type=Path)
    parser.add_argument("prior_fade", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    lovart, lovart_sha = load(args.lovart, (2560, 1440), LOVART_SHA)
    before, before_sha = load(args.before, (1280, 720), BEFORE_SHA)
    prior_fade, strip_sha = load(args.prior_fade, (1280, 720), STRIP_SHA)
    after, after_sha = load(args.after, (1280, 720))
    metrics = comparison_metrics(before, after)
    metrics["input_sha256"] = {
        "lovart_official_2x": lovart_sha, "comfyart_before_1x": before_sha,
        "comfyart_prior_full_height_fade_1x": strip_sha, "comfyart_after_1x": after_sha,
    }
    metrics["lovart_official_inner_bounds"] = LOVART_BOARD
    (args.output / "shadow-screen.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    panel_sheet([
        ("Lovart · official editable export", lovart.crop(LOVART_BOARD)),
        ("ComfyArt · neutral photo card", before),
        ("ComfyArt · prior full-height fade", prior_fade),
        ("ComfyArt · local radial trial", after),
    ], args.output / "sona-shadow-four-up.jpg", (640, 360), 2,
        "Equal 640px views. The right photo boundary stays intentional in the local trial.")
    close = (1092, 376, 1280, 552)
    panel_sheet([
        ("Neutral · before", before.crop(close)),
        ("Earlier gradient strip", prior_fade.crop(close)),
        ("Radial · local trial", after.crop(close)),
    ], args.output / "sona-shadow-detail.jpg", (376, 352), 3,
        "Same native bounds at 2x for inspection. The original photo and product stay in place.")


if __name__ == "__main__":
    main()
