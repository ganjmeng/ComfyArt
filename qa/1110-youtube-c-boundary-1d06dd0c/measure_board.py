"""Score a frozen first-stage comparison from the two unmodified PNGs."""
from __future__ import annotations

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


ARCHIVE = "04e9e6832f2c2d4a3e1f461443aa9dfb1bfdca21"
BLOB = f"https://github.com/ganjmeng/ComfyArt/blob/{ARCHIVE}/"
SOURCES = {
    "lovart": {
        "path": "911/lovart-ai/youtube-channel-banner/step-1-original.png",
        "sha256": "fe40c2ac372c4a83c48068350c51f04846544d1507ddacadb20d647fb5ea9c5f",
        "pixels": [2048, 1152],
    },
    "comfyart": {
        "path": "qa/1110-youtube-paid-board-1d06dd0c/supplier-original.png",
        "sha256": "d8854004c294c8d37ffb1e18ab3fe8b0553bbf2161210feb539ca6097643f2d5",
        "pixels": [2560, 1440],
    },
}
OFFSETS = [1, 4, 8, 16, 28]
CHROMA_MIN_EXCLUSIVE = 44
MIN_RGB_MAX_EXCLUSIVE = 205


def verified_media(root, definition):
    path = root / definition["path"]
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == definition["sha256"], path
    with Image.open(BytesIO(raw)) as image:
        assert image.format == "PNG" and list(image.size) == definition["pixels"], path
        return image.convert("RGB")


def runs(selected, min_width):
    events = np.flatnonzero(np.diff(np.pad(selected.astype(np.int8), (1, 1))))
    return [[int(left), int(right)] for left, right in zip(events[::2], events[1::2], strict=True)
            if right - left >= min_width]


def summarize(image):
    array = np.asarray(image, dtype=np.int16)
    height, width = array.shape[:2]
    red, green, blue = array.transpose(2,0,1)
    vivid = (array.max(axis=2)-array.min(axis=2)>CHROMA_MIN_EXCLUSIVE) & (
        array.min(axis=2)<MIN_RGB_MAX_EXCLUSIVE)
    strong_blue = (blue-red>28) & (blue-green>8) & (red<188)
    return {
        "exact_pixels": [width, height],
        "exact_16_9": width*9 == height*16,
        "lowest_28_rows_vivid": int(vivid[-28:].sum()),
        "lowest_28_rows_total_pixels": 28*width,
        "lowest_28_rows_vivid_percent": round(100*float(vivid[-28:].mean()), 4),
        "rows": [{"rows_up_from_lower_boundary_including_current": offset, "y_zero_based": height-offset,
                  "vivid_pixel_count": int(vivid[-offset].sum()),
                  "vivid_pixel_percent": round(100*float(vivid[-offset].mean()), 4),
                  "strong_blue_count": int(strong_blue[-offset].sum()),
                  "strong_blue_runs_x_half_open_w_min_width_0_8_percent": runs(
                      strong_blue[-offset], int(np.ceil(width*0.008)))} for offset in OFFSETS],
    }


def preview(images, output):
    tile_w = 630
    padding = 14
    cut_top = 2/3
    picture_h = 118
    canvas = Image.new("RGB", (2*tile_w+3*padding, picture_h+140), "#F2EFE8")
    draw = ImageDraw.Draw(canvas)
    for i, (side, picture) in enumerate(images.items()):
        x = padding + i*(tile_w+padding)
        w,h = picture.size
        panel = picture.crop((0, int(h*cut_top), w, h))
        panel.thumbnail((tile_w,picture_h), Image.Resampling.LANCZOS)
        label = "Lovart / original 2048x1152" if side=="lovart" else "ComfyArt / paid 2560x1440"
        draw.text((x, 13), label, fill="#192328", font_size=19)
        canvas.paste(panel, (x, 51))
        y = 50+panel.height+2
        draw.line((x,y,x+panel.width-1,y),fill="#C11946",width=2)
        draw.text((x,y+10), "Red line marks the original lower edge", fill="#192328", font_size=15)
        edge = picture.crop((0, h-56, w, h)).resize((630, 28), Image.Resampling.NEAREST)
        canvas.paste(edge, (x, y+39))
        draw.text((x, y+71), "Bottom 56 source rows (separate strip)", fill="#192328", font_size=14)
    canvas.save(output,quality=91,optimize=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("out",type=Path)
    args = parser.parse_args()
    images = {side: verified_media(args.archive, definition) for side,definition in SOURCES.items()}
    observed = {side: summarize(image) for side,image in images.items()}
    result = {
        "schema": 1, "skill": "youtube-channel-banner", "rank": 29, "issue": 1105, "draft_pr": 1110,
        "comfyart_head": "1d06dd0c193e6540c267cb1253e19fcad4cd4305",
        "frozen_answers": ["A","A","A"],
        "source_refs": 0,
        "sources": {side: {**definition,"immutable_url": BLOB+definition["path"]}
                    for side,definition in SOURCES.items()},
        "measure": {"selected_part": "full-width lowest edge of direction C, third strip of input board",
                    "algorithm": "a pixel is vivid if max RGB - min RGB > 44 and min RGB < 205",
                    "secondary_blue_runs": "B-R>28, B-G>8, R<188; retain intervals of at least 0.8% image width",
                    "rows_up_from_boundary": OFFSETS,
                    "coordinates": "integer source pixels, 0-based; interval right bound excluded",
                    "scope": "RGB diagnostic of visible edge content, does not predict continuation outside the PNG"},
        "results": observed,
        "historical_scope": {"supplier_task": "49d200638d184c80ab5172f1520a615f",
                             "historical_cost_usd": "0.09", "historical_live_approval_count": 1,
                             "direction_selected": False, "stage_two_quoted": False,
                             "comfyart_delivery": "real first-stage three-direction board, C cropped at lower edge",
                             "lovart_delivery_used": "real first-stage three-direction board only",
                             "visual_status": "HOLD"},
        "new_scope": {"supplier_calls": 0, "new_spend_usd": "0", "stage_two_replayed": False,
                      "asset_modified": False, "missing_content_reconstructed": False,
                      "full_task_acceptance_changed": False},
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out/"boundary-receipt.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    preview(images,args.out/"c-lower-edge-comparison.jpg")
    print(json.dumps({side: {"last_row_vivid_pct": row["rows"][0]["vivid_pixel_percent"],
                              "lowest_28_rows_vivid_pct": row["lowest_28_rows_vivid_percent"]}
                      for side,row in observed.items()},ensure_ascii=False))


if __name__ == "__main__":
    main()
