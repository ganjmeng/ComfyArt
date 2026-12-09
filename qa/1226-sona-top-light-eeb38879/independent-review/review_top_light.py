"""Compare the top transition in three original SONA artboard exports."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


BOARD = (1280, 720)
LOVART_SHA = "179fa49207df01220307e4260ef7dd30a6f2f19fbaa2a4b3a77a298b0b4d7afe"
BASELINE_SHA = "0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6"
LOVART_CROP = (640, 360, 1920, 1080)
PHOTO_TOP = 134
LOVART_TOP = 140
REGION = (616, 134, 1252, 212)
PRODUCT = (808, 228, 1060, 522)
SHADOW_TAIL = (1168, 404, 1252, 516)
TOP_SAMPLE = (730, 1130)
COEFFICIENTS = (0.2126, 0.7152, 0.0722)


def png(path, dimensions, expected=None):
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    if expected and digest != expected:
        raise ValueError(f"Input SHA-256 does not match the archive: {path}")
    with Image.open(BytesIO(data)) as picture:
        if picture.format != "PNG" or picture.size != dimensions:
            raise ValueError(f"Incorrect PNG dimensions: {path}")
        return picture.convert("RGBA"), digest


def luma(picture):
    return np.asarray(picture)[:, :, :3] @ COEFFICIENTS


def percentiles(values):
    return {f"p{p}": round(float(np.percentile(values, p)), 2) for p in (50, 90, 99)}


def at_width(picture, width):
    return picture.convert("RGB").resize((width, round(picture.height * width / picture.width)), Image.Resampling.LANCZOS)


def top_transitions(picture, top):
    full = luma(picture)
    left, right = TOP_SAMPLE
    sample = full[:, left:right]
    exterior = np.median(sample[top - 12:top - 2], axis=0)
    phone = luma(at_width(picture, 390))
    x0, x1 = [round(x * phone.shape[1] / BOARD[0]) for x in TOP_SAMPLE]
    y = round(top * phone.shape[0] / BOARD[1])
    phone_top = np.abs(np.diff(phone[y - 3:y + 4, x0:x1], axis=0))
    return {
        "top_y": top,
        "cross_top_1x": percentiles(np.abs(sample[top] - sample[top - 1])),
        "paper_to_first_12_rows": percentiles(exterior - sample[top:top + 12]),
        "max_row_step_per_column_at_390px": percentiles(phone_top.max(axis=0)),
    }


def evaluate_difference(baseline, candidate):
    previous = np.asarray(baseline)
    updated = np.asarray(candidate)
    changed = np.any(previous != updated, axis=2)
    x, y, right, bottom = REGION
    outside = changed.copy()
    outside[y:bottom, x:right] = False
    correction = luma(candidate) - luma(baseline)

    def count_inside(rect):
        x0, y0, x1, y1 = rect
        return int(changed[y0:y1, x0:x1].sum())

    return {
        "approved_rectangle": REGION,
        "changed_pixels": int(changed.sum()),
        "pixels_changed_outside_rectangle": int(outside.sum()),
        "product_pixels_changed": count_inside(PRODUCT),
        "shadow_tail_pixels_changed": count_inside(SHADOW_TAIL),
        "lowest_correction_rows_vertical_step": percentiles(
            np.abs(np.diff(correction[bottom - 4:bottom + 3, x:right], axis=0))
        ),
    }


def contact_sheet(path, panels):
    margin, panel_width, caption_height = 16, 390, 30
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    caption_font = ImageFont.truetype(font_path, 16)
    header_font = ImageFont.truetype(font_path, 22)
    grid = [(name, at_width(picture, panel_width)) for name, picture in panels]
    board_height = grid[0][1].height
    height = 2 * margin + 37 + caption_height + board_height
    sheet = Image.new("RGB", (margin + len(grid) * (panel_width + margin), height), "#eeefef")
    draw = ImageDraw.Draw(sheet)
    draw.text((margin, margin - 1), "SONA Mini 2 · archived desktop artworks at 390 px", font=header_font, fill="#22323b")
    for column, (name, picture) in enumerate(grid):
        x = margin + (panel_width + margin) * column
        draw.text((x, margin + 36), name, font=caption_font, fill="#34525e")
        sheet.paste(picture, (x, margin + caption_height + 35))
    sheet.save(path, quality=95, subsampling=0)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--lovart", type=Path, required=True)
    cli.add_argument("--baseline", type=Path, required=True)
    cli.add_argument("--candidate", type=Path)
    cli.add_argument("--output", type=Path, required=True)
    options = cli.parse_args()

    lovart_png, lovart_digest = png(options.lovart, (2560, 1440), LOVART_SHA)
    lovart_board = lovart_png.crop(LOVART_CROP)
    baseline, base_digest = png(options.baseline, BOARD, BASELINE_SHA)
    measured = {
        "lovart_source_sha256": lovart_digest,
        "lovart_board_crop": LOVART_CROP,
        "baseline_sha256": base_digest,
        "top_sample_half_open_columns": TOP_SAMPLE,
        "lovart": top_transitions(lovart_board, LOVART_TOP),
        "comfyart_before": top_transitions(baseline, PHOTO_TOP),
    }
    options.output.mkdir(parents=True, exist_ok=True)
    if options.candidate:
        candidate, digest = png(options.candidate, BOARD)
        measured["candidate_sha256"] = digest
        measured["comfyart_after"] = top_transitions(candidate, PHOTO_TOP)
        measured["difference"] = evaluate_difference(baseline, candidate)
        before = measured["comfyart_before"]
        after = measured["comfyart_after"]
        delta = measured["difference"]
        measured["screen_pass"] = (
            0 < delta["changed_pixels"]
            and delta["pixels_changed_outside_rectangle"] == 0
            and after["cross_top_1x"]["p90"] <= 95
            and after["max_row_step_per_column_at_390px"]["p90"] < before["max_row_step_per_column_at_390px"]["p90"]
        )
        contact_sheet(options.output / "sona-top-light-390.jpg", [
            ("Lovart · archived comparison", lovart_board),
            ("ComfyArt · accepted shadow edit", baseline),
            ("ComfyArt · added top-light layer", candidate),
        ])
    (options.output / "top-light-evidence.json").write_text(json.dumps(measured, indent=2) + "\n")
    print(json.dumps(measured, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
