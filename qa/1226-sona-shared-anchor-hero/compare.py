"""Render manually marked product geometry from pinned, full-frame SONA PNGs."""
import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CONFIG = Path(__file__).with_name("landmarks.json")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
KNOB = "#ffbf56"
BODY = "#7bdbff"


def measure(root, panel, preview_width):
    source = root / panel["file"]
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if digest != panel["sha256"]:
        raise ValueError(f"SHA-256 mismatch: {panel['file']}")
    with Image.open(source) as original:
        dimensions = list(original.size)
        preview = original.convert("RGB")
    preview.thumbnail((preview_width, preview_width), Image.Resampling.LANCZOS)
    if preview.width != preview_width:
        raise ValueError(f"Unexpected preview width: {panel['file']}")
    lines = ImageDraw.Draw(preview)
    for key, color in (("knob", KNOB), ("body", BODY)):
        left, right, y = panel[key]
        if not (0 <= left < right < preview.width and 0 <= y < preview.height):
            raise ValueError(f"Landmark outside image: {panel['file']} {key}")
        lines.line((left, y, right, y), fill=color, width=3)
        for x in (left, right):
            lines.line((x, y - 5, x, y + 5), fill=color, width=2)
    knob = panel["knob"][1] - panel["knob"][0]
    left, right, _ = panel["body"]
    body = right - left
    return preview, {
        **panel,
        "source_dimensions": dimensions,
        "preview_dimensions": list(preview.size),
        "knob_width_px": knob,
        "body_width_px": body,
        "knob_to_body_pct": round(100 * knob / body, 1),
        "body_to_frame_pct": round(100 * body / preview.width, 1),
        "body_center_x_pct": round(50 * (right + left) / preview.width, 1),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    cfg = json.loads(CONFIG.read_text())
    width = cfg["preview_width"]
    panels = [measure(args.archive, panel, width) for panel in cfg["panels"]]
    rows = [panels[:2], panels[2:]]
    gap, heading, caption = 24, 42, 30
    heights = [max(image.height for image, _ in row) for row in rows]
    sheet = Image.new("RGB", (2 * width + 3 * gap, 86 + sum(h + heading + caption for h in heights) + gap * 2), "#f4f3ef")
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.truetype(FONT, 24)
    label = ImageFont.truetype(FONT, 18)
    detail = ImageFont.truetype(FONT, 14)
    draw.text((gap, 18), "SONA Mini 2 | Paid product anchor and hero", fill="#101419", font=title)
    draw.text((gap, 54), "Amber: knob width   Blue: body width   Full images at a common 640 px width", fill="#414a50", font=detail)
    y = 86
    for row, height in zip(rows, heights):
        for col, (preview, item) in enumerate(row):
            x = gap + col * (width + gap)
            draw.text((x, y + 8), f"{item['service']}  /  {item['stage']}", fill="#101419", font=label)
            sheet.paste(preview, (x, y + heading))
            draw.text(
                (x, y + heading + height + 7),
                f"Knob/body {item['knob_to_body_pct']:.1f}%  |  Body/frame {item['body_to_frame_pct']:.1f}%  |  Body center x {item['body_center_x_pct']:.1f}%",
                fill="#414a50",
                font=detail,
            )
        y += height + heading + caption + gap
    args.output.mkdir(parents=True, exist_ok=True)
    sheet.save(args.output / "sona-anchor-hero.jpg", quality=94, subsampling=0, optimize=True)
    (args.output / "receipt.json").write_text(json.dumps({
        "method": "Manual silhouette landmarks at a common preview width. Descriptive, not an identity score.",
        "new_supplier_calls": 0,
        "new_supplier_cost_usd": 0,
        "panels": [item for _, item in panels],
    }, indent=2) + "\n")


if __name__ == "__main__":
    main()
