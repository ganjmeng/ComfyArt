"""Measure physical Dihua storefront details from frozen existing files."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps


FROZEN = {
    "reference": ("395aae432cfebaedbf8677feb87cdaad4e2966de45d6aebc28ae2534fa3b7a75", (2400, 1800)),
    "paid": ("6edf768a9c623cd0a02ab03d8f20430cf2f9142eb86967809e78965c91c92e6d", (1664, 2224)),
    "native": ("668b0e898a868f4d0bca09fa84edf0bc62d76e39c6dfd3c48c7c03d88963594c", (1536, 2048)),
}
PHOTO_RECT = (104, 555, 1432, 1551)
EVIDENCE_SHA = "a5f2060db695ec1ddfcc203f81d53d6e97177209daae070fecb3ecdaedae4c1d"
PAID_RECEIPT_SHA = "19f8b7f028a15d6e26413e571811cf67c317c7c7870dc65cb536bc7f236a89b4"
DETAILS = [
    ("awning_blue", "藍色棚牌 · 兩列細字", (533, 1277, 703, 1381), (373, 1581, 522, 1664)),
    ("red_storefront", "紅色直招 · 保留大字層級", (535, 1550, 796, 1800), (410, 1755, 570, 1945)),
    ("stone_plaque", "右側石匾 · 保留主要結構", (2010, 1282, 2395, 1448), (1350, 1580, 1613, 1730)),
]
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def open_image(path, key):
    expected, size = FROZEN[key]
    assert sha(path) == expected, path
    with Image.open(path) as image:
        assert image.size == size
        assert image.format == ("JPEG" if key == "reference" else "PNG")
        return image.convert("RGB")


def load_json(path, pin):
    assert sha(path) == pin, path
    return json.loads(path.read_text())


def measure(delta):
    return {
        "mean_absolute_rgb_code_value_difference": round(float(delta.mean()), 3),
        "p95_absolute_rgb_code_value_difference": int(np.percentile(delta, 95)),
        "share_rgb_code_value_difference_at_most_8": round(float(np.mean(delta <= 8)), 5),
    }


def transform(box):
    x0, y0, x1, y1 = PHOTO_RECT
    w, h = FROZEN["reference"][1]
    xmin, ymin, xmax, ymax = box
    return (x0 + round(xmin * (x1 - x0) / w), y0 + round(ymin * (y1 - y0) / h),
            x0 + round(xmax * (x1 - x0) / w), y0 + round(ymax * (y1 - y0) / h))


def make_sheet(channels, output):
    board = Image.new("RGB", (1160, 848), "#f4f1e8")
    draw = ImageDraw.Draw(board)
    caption = ImageFont.truetype(FONT, 16, index=3)
    label = ImageFont.truetype(FONT, 20, index=3)
    title = ImageFont.truetype(FONT, 26, index=3)
    columns = [(21, "CC0 迪化街實拍"), (401, "ComfyArt 實付模型成片"), (781, "ComfyArt 同源可編輯排版")]
    draw.text((21, 16), "立面之間 · 同一場景的細節核對", font=title, fill="#26231d")
    for x, heading in columns:
        draw.text((x, 62), heading, font=label, fill="#26231d")
    for i, (_, detail, ref_box, paid_box) in enumerate(DETAILS):
        top = 100 + i * 232
        draw.rounded_rectangle((10, top - 7, 1150, top + 213), radius=9, fill="#fffdf7")
        draw.text((21, top), detail, font=label, fill="#362e28")
        for ((x, _), channel, box) in zip(columns, channels, (ref_box, paid_box, transform(ref_box)), strict=True):
            crop = ImageOps.contain(channel.crop(box), (354, 174), Image.Resampling.LANCZOS)
            board.paste(crop, (x, top + 31))
    draw.text((21, 802), "三列均為照片或既有真輸出裁片。藍牌、紅招及石匾保留周圍實景供定位。",
              font=caption, fill="#423d36")
    draw.text((21, 823), "目前無 Lovart 同案原件。", font=caption, fill="#423d36")
    board.save(output, quality=92, optimize=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("reference", "paid", "native", "native_evidence", "paid_receipt", "sheet"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    reference = open_image(args.reference, "reference")
    paid = open_image(args.paid, "paid")
    native = open_image(args.native, "native")
    receipt = load_json(args.paid_receipt, PAID_RECEIPT_SHA)
    evidence = load_json(args.native_evidence, EVIDENCE_SHA)
    assert receipt["original_sha256"] == receipt["canvas_sha256"] == FROZEN["paid"][0]
    assert receipt["delivered_pixels"] == list(FROZEN["paid"][1])
    assert receipt["left_same_case_output"] is None
    assert evidence["verified"] and evidence["original_and_placement_share_asset"]
    assert evidence["whole_photo_preserved"] and evidence["reopened_png_matches_delivery"]
    assert evidence["independent_text_layers"] == 4
    assert evidence["canvas_source_sha256"] == FROZEN["reference"][0]
    assert evidence["png_sha256"] == FROZEN["native"][0]
    [placement] = evidence["board"]["images"]
    assert (placement["x"], placement["y"], placement["x"] + placement["w"],
            placement["y"] + placement["h"]) == PHOTO_RECT
    assert placement["crop"] == {"topLeft": {"x": 0, "y": 0}, "bottomRight": {"x": 1, "y": 1}}
    output = native.crop(PHOTO_RECT)
    expected = reference.resize(output.size, Image.Resampling.BICUBIC)
    delta = np.abs(np.asarray(output, dtype=np.int16) - np.asarray(expected, dtype=np.int16))
    per_area = {}
    for key, _, ref_box, paid_box in DETAILS:
        x0, y0, x1, y1 = transform(ref_box)
        left, top = PHOTO_RECT[:2]
        per_area[key] = {"reference_xyxy": ref_box, "paid_xyxy": paid_box,
                         "native_xyxy": (x0, y0, x1, y1),
                         "native_vs_resampled_reference": measure(delta[y0-top:y1-top, x0-left:x1-left])}
    make_sheet((reference, paid, native), args.sheet)
    result = {
        "scope": "existing frozen CC0 photograph, paid right original, prior exact native right export, manual local signage audit",
        "lovart_same_case_original": None,
        "source_and_outputs": {k: {"sha256": sha, "pixels": size} for k, (sha, size) in FROZEN.items()},
        "native_receipt_sha256": EVIDENCE_SHA,
        "paid_receipt_sha256": PAID_RECEIPT_SHA,
        "native_full_reference_inset_xyxy": PHOTO_RECT,
        "native_source_box_sampling": "complete source, expected pixels independently bicubic-resampled by Pillow",
        "native_full_photo_vs_resampled_reference": measure(delta),
        "sign_areas": per_area,
        "paid_visual_observation": {
            "awning_blue": "Two source baselines are visible; paid sign has changed strokes and source numeric row cannot be read.",
            "red_storefront": "Same location, color and prominent large lettering; small decorative characters differ.",
            "stone_plaque": "Base, light stone, three character reliefs and adjacent ornament retain layout, with visible contour variation.",
        },
        "new_provider_calls": 0,
        "new_spend_usd": "0",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
