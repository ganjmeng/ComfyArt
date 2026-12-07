"""Create a review sheet from unchanged SONA reference and candidate PNGs."""
import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROLES = ("Product anchor", "Hero", "Core benefits", "Specifications")
PANEL_WIDTH = 610
PANEL_HEIGHT = 345
GAP = 24


def fit_preview(source, box):
    with Image.open(source) as original:
        preview = original.convert("RGB")
    preview.thumbnail(box, Image.Resampling.LANCZOS)
    return preview


def describe(source):
    with Image.open(source) as original:
        width, height = original.size
        encoding = original.format
    return {
        "file": source.name,
        "width": width,
        "height": height,
        "encoding": encoding,
        "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, nargs=4)
    parser.add_argument("candidate", type=Path, nargs=4)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    title = ImageFont.truetype(font_path, 24)
    label = ImageFont.truetype(font_path, 17)
    small = ImageFont.truetype(font_path, 13)
    panel_left = (GAP, GAP * 2 + PANEL_WIDTH)
    row_height = PANEL_HEIGHT + 64
    sheet = Image.new("RGB", (2 * PANEL_WIDTH + GAP * 3, 68 + row_height * len(ROLES)), "#f2f2ef")
    draw = ImageDraw.Draw(sheet)
    for x, heading in zip(panel_left, ("Lovart · frozen originals", "ComfyArt · current originals")):
        draw.text((x, 20), heading, font=title, fill="#171b20")
    manifest = {}
    for index, (role, before, after) in enumerate(zip(ROLES, args.reference, args.candidate)):
        row_top = 62 + index * row_height
        manifest[role] = {}
        for key, x, source in zip(("reference", "candidate"), panel_left, (before, after)):
            meta = manifest[role][key] = describe(source)
            draw.text((x, row_top), role, font=label, fill="#171b20")
            draw.text((x + PANEL_WIDTH, row_top + 2), f"{meta['width']} × {meta['height']} {meta['encoding']}",
                      font=small, fill="#3f4851", anchor="ra")
            draw.rectangle((x, row_top + 28, x + PANEL_WIDTH, row_top + 28 + PANEL_HEIGHT), fill="#e2e3e1")
            preview = fit_preview(source, (PANEL_WIDTH, PANEL_HEIGHT))
            sheet.paste(preview, (x + (PANEL_WIDTH - preview.width) // 2,
                                  row_top + 28 + (PANEL_HEIGHT - preview.height) // 2))
    sheet.save(args.output / "sona-originals-comparison.jpg", quality=92, optimize=True, subsampling=0)
    (args.output / "originals.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
