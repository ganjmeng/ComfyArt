"""Recalculate the archived Alex Chen direction C avatar stress test."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
DEFAULT_ARCHIVE = HERE.parent.parent / "comfyart-1118-c-shifted-mobile" / "native-02"
PNG_NAME = "direction-c-native-preview.png"
PNG_SHA = "69d73c81a79343f196b49985181d26d0452d68546c11b557eaed7471026a4314"
PRIOR_RECEIPT_SHA = "2d8c513da54513fdc35ba2c9eae0e44b8fa7167a1138fbe35cfd2195c5094923"
PAID_BOARD_SHA = "f1095f429fe8cb6c50491c74c309b4c79dc2cc3a1be609391caeb77b129e5c73"
WIDTH, HEIGHT = 1584, 396
CROP_WIDTH = 1332
OFFSETS = range(WIDTH - CROP_WIDTH + 1)
CENTER = 126
VIEW_WIDTH = 390
VIEW_HEIGHT = round(HEIGHT * VIEW_WIDTH / CROP_WIDTH)
ELLIPSE = (24, 160, 404, 540)
RECTANGLE = (1, 150, 485, 395)
BACKGROUND = (7, 27, 49)


def read_verified(path, expected_sha):
    data = path.read_bytes()
    assert sha256(data).hexdigest() == expected_sha, path
    return data


def make_overlay(bounds, shape):
    image = Image.new("1", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    if shape == "ellipse":
        draw.ellipse(bounds, fill=1)
    else:
        x1, y1, x2, y2 = bounds
        draw.rectangle((x1, y1, x2 - 1, y2 - 1), fill=1)
    return image


def audit(photo, glyphs, overlay, viewport_fixed, threshold):
    rows = []
    for name, (x1, y1, x2, y2) in glyphs:
        assert all(offset <= x1 and x2 <= offset + CROP_WIDTH for offset in OFFSETS)
        if y2 <= overlay.getbbox()[1]:
            rows.append({"line": name, "box_xyxy": [x1, y1, x2, y2], "covered_ink": [0] * len(OFFSETS),
                         "total_ink": None, "first_overlap": None})
            continue
        # Texture starts at x=1034. The three affected lines lie wholly within the
        # fixture's flat RGB background, so any RGB difference is literal ink.
        assert x1 >= OFFSETS[-1] and x2 < 1034
        region = photo[y1:y2, x1:x2, :]
        delta = np.max(np.abs(region - BACKGROUND), axis=2)
        ink_mask = delta >= threshold
        hits = []
        mask = np.asarray(overlay)
        for offset in OFFSETS:
            shift = offset if viewport_fixed else 0
            hits.append(int(np.count_nonzero(ink_mask & mask[y1:y2, x1 - shift:x2 - shift])))
        rows.append({"line": name, "box_xyxy": [x1, y1, x2, y2], "covered_ink": hits,
                     "total_ink": int(ink_mask.sum()),
                     "first_overlap": next((offset for offset, count in enumerate(hits) if count), None)})
    totals = [sum(counts) for counts in zip(*(row["covered_ink"] for row in rows), strict=True)]
    worst = max(totals)
    representative = {}
    for offset in (0, CENTER, OFFSETS[-1]):
        representative[str(offset)] = {row["line"]: row["covered_ink"][offset] for row in rows}
    no_overlap = [offset for offset, total in zip(OFFSETS, totals, strict=True) if total == 0]
    return {
        "passing_positions": len(no_overlap),
        "passing_offsets": no_overlap,
        "worst_covered_ink": worst,
        "worst_offsets": [offset for offset, total in zip(OFFSETS, totals, strict=True) if total == worst] if worst else [],
        "sample_counts": representative,
        "lines": rows,
    }


def thumbnail(original, overlay, offset, viewport_fixed):
    crop = (offset, 0, offset + CROP_WIDTH, HEIGHT)
    data = original.crop(crop)
    mask_box = (0, 0, CROP_WIDTH, HEIGHT) if viewport_fixed else crop
    data.paste((86, 108, 133), (0, 0, CROP_WIDTH, HEIGHT), overlay.crop(mask_box))
    return data.resize((VIEW_WIDTH, VIEW_HEIGHT), Image.Resampling.LANCZOS)


def evidence_sheet(original, ellipse, rectangle, metrics):
    sheet = Image.new("RGB", (832, 610), "#edf3f7")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype("DejaVuSans.ttf", 13)
    title = ImageFont.truetype("DejaVuSans-Bold.ttf", 22)
    label = ImageFont.truetype("DejaVuSans-Bold.ttf", 14)
    draw.text((16, 13), "Alex Chen C · avatar occlusion stress test", fill="#183451", font=title)
    draw.text((16, 44), "One archived 1584 × 396 native PNG. Each 1332 px crop is shown at 390 px in its original ratio.",
              fill="#334e66", font=font)
    draw.text((16, 70), "Centered crop · x = 126", fill="#183451", font=label)
    draw.text((422, 70), "Worst tested crop · x = 252", fill="#183451", font=label)
    rows = (
        ("Source-fixed avatar circle", ellipse, False, "source_fixed_circle"),
        ("Viewport-fixed avatar circle", ellipse, True, "viewport_fixed_circle"),
        ("Viewport-fixed rectangle", rectangle, True, "viewport_fixed_reservation"),
    )
    for (header, overlay, viewport_fixed, key), y in zip(rows, (104, 257, 410), strict=True):
        for offset, x in ((CENTER, 16), (OFFSETS[-1], 422)):
            data = metrics[key]["sample_counts"][str(offset)]
            count = sum(data.values())
            draw.text((x, y), f"{header} · {count:,} ink pixels covered", fill="#183451", font=font)
            sheet.paste(thumbnail(original, overlay, offset, viewport_fixed), (x, y + 22))
    draw.text((16, 568), "Gray shows the simulated overlay on a copy of the archived PNG.",
              fill="#334e66", font=font)
    draw.text((16, 589), "Independent C comparison preview. Live direction unselected. LinkedIn placement and final delivery HOLD.",
              fill="#334e66", font=font)
    encoded = BytesIO()
    sheet.save(encoded, format="PNG", optimize=True)
    return encoded.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--check", action="store_true", help="compare saved outputs without writing")
    args = parser.parse_args()
    png = read_verified(args.archive / PNG_NAME, PNG_SHA)
    prior = json.loads(read_verified(args.archive / "receipt.json", PRIOR_RECEIPT_SHA))
    assert prior["preview_sha256"] == PNG_SHA and prior["source_sha256"] == PAID_BOARD_SHA
    assert prior["right_direction_answer"] is None and prior["verified"]
    assert prior["avatar_and_text_audit"]["bounds"] == list(RECTANGLE)
    glyphs = [(line, box) for entry in prior["avatar_and_text_audit"]["glyphs"]
              for line, box in zip(entry["copy"].split("\n"), entry["visual_line_ink_bboxes"], strict=True)]
    with Image.open(BytesIO(png)) as image:
        assert image.format == "PNG" and image.size == (WIDTH, HEIGHT)
        original = image.convert("RGB")
    photo = np.asarray(original, dtype=np.int16)
    ellipse = make_overlay(ELLIPSE, "ellipse")
    rectangle = make_overlay(RECTANGLE, "rectangle")
    cases = {
        "source_fixed_circle": (ellipse, False),
        "source_fixed_reservation": (rectangle, False),
        "viewport_fixed_circle": (ellipse, True),
        "viewport_fixed_reservation": (rectangle, True),
    }
    metrics = {name: audit(photo, glyphs, overlay, fixed, 1) for name, (overlay, fixed) in cases.items()}
    stronger = {name: audit(photo, glyphs, overlay, fixed, 64)["passing_positions"]
                for name, (overlay, fixed) in cases.items()}
    passes = {name: entry["passing_positions"] for name, entry in metrics.items()}
    assert passes == stronger == dict(zip(cases, (253, 253, 142, 50), strict=True))
    assert [metrics[k]["worst_covered_ink"] for k in cases] == [0, 0, 2104, 7256]
    sheet = evidence_sheet(original, ellipse, rectangle, metrics)
    receipt = {
        "schema": "comfyart-mobile-avatar-occlusion-v1",
        "case": {"skill_rank": 37, "issue": 1116, "pr": 1118, "name": "Alex Chen"},
        "source": {"filename": PNG_NAME, "format": "PNG", "dimensions": [WIDTH, HEIGHT], "sha256": PNG_SHA,
                   "prior_receipt_filename": "receipt.json", "prior_receipt_sha256": PRIOR_RECEIPT_SHA,
                   "parent_paid_direction_board_sha256": PAID_BOARD_SHA,
                   "source_commit_tree_dist": prior["pins"]},
        "scope": {"stage": "independent native C comparison preview", "status": "HOLD",
                  "right_actual_direction_answer": None, "left_actual_stage": "historical selected C final",
                  "left_original_used_in_pixel_measurement": False,
                  "publisher_geometry_tested": False, "final_delivery_accepted": False,
                  "external_requests": 0, "new_supplier_spend_usd": 0},
        "method": {"horizontal_crop_width": CROP_WIDTH, "crop_offsets_inclusive": [0, OFFSETS[-1]],
                   "crop_count": len(OFFSETS), "crop_only_passing_positions": len(OFFSETS),
                   "centered_crop": [CENTER, 0, CENTER + CROP_WIDTH, HEIGHT],
                   "circle_pillow_inclusive_xyxy": list(ELLIPSE), "rectangle_half_open_xyxy": list(RECTANGLE),
                   "viewport_fixed_rule": "shift the overlay and crop together by each integer x offset",
                   "flat_background_rgb": list(BACKGROUND),
                   "ink_threshold_max_channel_delta": 1, "stronger_threshold_max_channel_delta": 64,
                   "unit": "original source RGB pixels, counted before 390 px viewport downsampling",
                   "no_total_ink_meaning": "text line lies above both masks; total not needed for this audit"},
        "passing_positions_at_stronger_threshold": stronger,
        "results": metrics,
        "comparison": {"filename": "avatar-390-comparison.png", "sha256": sha256(sheet).hexdigest(),
                       "size_bytes": len(sheet), "thumbnail_width": VIEW_WIDTH, "thumbnail_height": VIEW_HEIGHT},
    }
    outputs = {
        "receipt.json": (json.dumps(receipt, ensure_ascii=False, indent=2) + "\n").encode(),
        "avatar-390-comparison.png": sheet,
    }
    for name, data in outputs.items():
        path = HERE / name
        if args.check:
            assert path.read_bytes() == data, path
        else:
            path.write_bytes(data)
    print("Verified 253 offsets with both anchoring modes and two ink thresholds.")
    print(passes)


if __name__ == "__main__":
    main()
