"""Create a full-frame comparison from the six original YEBAI LAB direction boards."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
DEFAULT_ARCHIVE = HERE.parents[1] / "comfyart-911-frozen-evidence"
LEFT_DIR = "911/creator-identity/lovart/originals"
RIGHT_DIR = "qa/1100-yebai-grounded-b0d10906/live"
LEFT_PIN = "2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef"
RIGHT_PIN = "844428551e46d5cfa33f6f615c9f77dee27e8900"
ROWS = (
    (
        "A 微线档案",
        "turn2-02.png", "bbe834eec3d91d3d15c67dba1f6ff50353eec8ae507f3a9a4ba305d0b32aef13",
        "board-01.png", "57e37bc50c315e5ea6f834988bd251457821765722c96810743daeccaef0984e",
    ),
    (
        "B 暗房田野",
        "turn2-03.png", "0b3c4e51f9d93905c2154a27ab7edf0dd0871745733a2d84fa1b42fa0ff32d1e",
        "board-02.png", "bc78272a636079d388c14b2367b2704fb95e565681f494fa6c1842709b576366",
    ),
    (
        "C 田野笔记白",
        "turn2-01.png", "9936418e7e1335aaedc4e80d59275477478b3ea04193cae02a1311ef60d76696",
        "board-03.png", "8d6664cb8425ac08738dec23a77692b4946d539697b608e686bf92798ab336a2",
    ),
)
FONT_ROOT = Path("/usr/share/fonts/opentype/noto")
WIDTH = 1400
TILE = (672, 378)
ROW_TOPS = (137, 549, 961)
HEIGHT = 1393
BUDGET_BYTES = 750_000
OUTPUT_NAME = "yebai-abc-originals.jpg"


def original(archive, relative_path, expected_sha, dimensions, pin):
    data = (archive / relative_path).read_bytes()
    assert sha256(data).hexdigest() == expected_sha, relative_path
    with Image.open(BytesIO(data)) as source:
        assert source.format == "PNG" and source.size == dimensions, relative_path
        preview = source.convert("RGB").resize(TILE, Image.Resampling.LANCZOS)
    return preview, {"relative_path": relative_path, "sha256": expected_sha, "dimensions": dimensions,
                     "format": "PNG", "public_source_pin": pin}


def fonts(size, bold=False):
    weight = "Bold" if bold else "Regular"
    return ImageFont.truetype(FONT_ROOT / f"NotoSansCJK-{weight}.ttc", size, index=2)


def build(archive):
    sheet = Image.new("RGB", (WIDTH, HEIGHT), "#f1f3f4")
    draw = ImageDraw.Draw(sheet)
    ink, secondary = "#183145", "#445d6b"
    left_x, right_x = 22, 706
    title, label, note = fonts(30, True), fonts(20, True), fonts(17)
    draw.text((left_x, 15), "野白电台 YEBAI LAB · 三方向板原件", font=title, fill=ink)
    draw.text((left_x, 62), "两侧历史均待选；B 的选择和理由只用于本机 QA 回放。", font=note, fill=secondary)
    draw.text((left_x, 94), "Lovart 历史原件 · 2048 × 1152", font=label, fill=ink)
    draw.text((right_x, 94), "ComfyArt 实付原件 · 2560 × 1440", font=label, fill=ink)
    draw.line((left_x, 126, WIDTH - left_x, 126), fill="#cad4da", width=1)

    sources = []
    for row, top in zip(ROWS, ROW_TOPS, strict=True):
        name, left_name, left_sha, right_name, right_sha = row
        badge = name if not name.startswith("B") else name + " · 本机 QA 回放项"
        draw.text((left_x, top), badge, font=note, fill=ink)
        records = {}
        for side, x, relative, digest, dims, pin in (
            ("lovart", left_x, f"{LEFT_DIR}/{left_name}", left_sha, (2048, 1152), LEFT_PIN),
            ("comfyart", right_x, f"{RIGHT_DIR}/{right_name}", right_sha, (2560, 1440), RIGHT_PIN),
        ):
            tile, record = original(archive, relative, digest, dims, pin)
            y = top + 26
            sheet.paste(tile, (x, y))
            record["display_box_xyxy"] = [x, y, x + TILE[0], y + TILE[1]]
            records[side] = record
        sources.append({"direction": name, "sources": records})
    draw.text((left_x, 1373), "整图等宽缩览。两侧均为第一阶段方向板，独立渠道成品及视觉验收仍待完成。",
              font=fonts(14), fill=secondary)

    for quality in (92, 90, 88, 86):
        output = BytesIO()
        sheet.save(output, format="JPEG", quality=quality, subsampling=0, optimize=True, progressive=True)
        data = output.getvalue()
        if len(data) < BUDGET_BYTES:
            break
    assert len(data) < BUDGET_BYTES
    receipt = {
        "schema": "comfyart-yebai-abc-originals-contact-sheet-v1",
        "case": {"rank": 25, "issue": 1099, "pr": 1100},
        "scope": {
            "stage": "before_direction_selection",
            "historical_lovart_direction": None,
            "historical_comfyart_direction": None,
            "local_qa_replay_direction": "B",
            "qa_selection_or_reason_claims_historical_user_choice": False,
            "contact_sheet_calls_suppliers": False,
            "supplier_spend_usd": 0,
            "visual_full_skill_accepted": False,
        },
        "method": "Full original frames resized proportionally; labels live outside image bounds.",
        "sources": sources,
        "output": {"filename": OUTPUT_NAME, "sha256": sha256(data).hexdigest(), "bytes": len(data),
                   "dimensions": [WIDTH, HEIGHT], "image_display_dimensions": TILE, "jpeg_quality": quality},
    }
    return data, receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--check", action="store_true", help="verify saved files without rewriting them")
    args = parser.parse_args()
    jpeg, receipt = build(args.archive)
    for filename, data in ((OUTPUT_NAME, jpeg),
                           ("receipt.json", (json.dumps(receipt, ensure_ascii=False, indent=2) + "\n").encode())):
        path = HERE / filename
        if args.check:
            assert path.read_bytes() == data, path
        else:
            path.write_bytes(data)
    print(receipt["output"]["sha256"], receipt["output"]["bytes"])


if __name__ == "__main__":
    main()
