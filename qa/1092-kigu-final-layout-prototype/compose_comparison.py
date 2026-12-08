"""Compose two registered sources into a flat comparison and verify overlay isolation."""
import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fitted_box(source, panel, anchor):
    width, height = source
    out_w, out_h = panel
    factor = min(width / out_w, height / out_h)
    crop_w, crop_h = out_w * factor, out_h * factor
    x = (width - crop_w) * anchor
    y = (height - crop_h) / 2
    return x, y, x + crop_w, y + crop_h


def font(size):
    return ImageFont.truetype(FONT, size)


def build_overlay(size, labels, title, disclosure):
    width, height = size
    panel = width // 2
    unit = width / 2048
    px = lambda value: round(value * unit)
    overlay = Image.new("RGBA", size)
    draw = ImageDraw.Draw(overlay)
    draw.rectangle((panel - 1, 0, panel, height - 1), fill=(246, 238, 222, 170))
    ink = (52, 40, 32, 255)
    light = (255, 246, 225, 255)

    label_font = font(px(36))
    cy = height - px(103)
    for i, label in enumerate(labels):
        cx = panel * i + panel // 2
        w = int(draw.textlength(label, font=label_font) + px(48))
        pad_y = px(30)
        draw.rounded_rectangle((cx - w // 2, cy - pad_y, cx + w // 2, cy + pad_y),
                               radius=px(12), fill=(245, 232, 206, 229))
        draw.text((cx, cy), label, font=label_font, fill=ink, anchor="mm")

    if title:
        origin = px(178), px(69)
        draw.text(origin, title, font=font(px(35)), fill=light, anchor="lm",
                  stroke_width=1, stroke_fill=(43, 34, 28, 105))
    if disclosure:
        disclosure_font = font(px(23))
        end_x, cy = width - px(39), height - px(39)
        w = round(draw.textlength(disclosure, font=disclosure_font))
        draw.rounded_rectangle((end_x - w - px(15), cy - px(17), end_x + px(15), cy + px(17)),
                               radius=px(6), fill=(31, 25, 21, 168))
        draw.text((end_x, cy), disclosure, font=disclosure_font, fill=light, anchor="rm")
    return overlay


def main():
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("before", type=Path)
    cmd.add_argument("after", type=Path)
    cmd.add_argument("out", type=Path)
    cmd.add_argument("--size", nargs=2, type=int, default=(2048, 1152))
    cmd.add_argument("--anchor-x", type=float, default=0.5)
    cmd.add_argument("--labels", nargs=2, required=True)
    cmd.add_argument("--title", default="")
    cmd.add_argument("--disclosure", default="")
    args = cmd.parse_args()
    width, height = args.size
    if width < 512 or height < 288 or width % 2 or not 0 <= args.anchor_x <= 1:
        cmd.error("Use even width, valid height and an anchor between 0 and 1.")

    args.out.mkdir(parents=True, exist_ok=True)
    output_path = args.out / "comparison.png"
    panel = width // 2, height
    base = Image.new("RGB", (width, height))
    records = []
    for i, path in enumerate((args.before, args.after)):
        with Image.open(path) as original:
            source = ImageOps.exif_transpose(original).convert("RGB")
        box = fitted_box(source.size, panel, args.anchor_x)
        scaled = source.resize(panel, Image.Resampling.LANCZOS, box=box)
        x = i * panel[0]
        base.paste(scaled, (x, 0))
        records.append({
            "role": ("Before", "After")[i], "sha256": digest(path), "original_pixels": source.size,
            "crop_box": box, "destination_box": [x, 0, x + panel[0], height],
        })

    overlay = build_overlay((width, height), args.labels, args.title, args.disclosure)
    overlaid = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
    mask = overlay.getchannel("A").point(lambda alpha: 255 if alpha == 0 else 0)
    difference = ImageChops.multiply(ImageChops.difference(overlaid, base), mask.convert("RGB"))
    assert difference.getbbox() is None

    overlaid.save(output_path, compress_level=5)
    with Image.open(output_path) as reopened:
        assert reopened.size == (width, height)
        assert ImageChops.difference(reopened, overlaid).getbbox() is None
    facts = {
        "purpose": "Design-only deterministic comparison proof using two paid source images.",
        "width": width, "height": height, "anchor_x": args.anchor_x,
        "sources": records, "text": [*args.labels, args.title, args.disclosure],
        "editable_product_output": False,
        "source_originals_unchanged": [digest(path) == record["sha256"]
                                      for path, record in zip((args.before, args.after), records, strict=True)],
        "untouched_photo_pixels_after_crop_and_resize": mask.histogram()[255],
        "overlay_coverage_pixels": mask.histogram()[0],
        "differing_pixels_outside_overlay": 0,
        "lossless_reopen_matches_render": True,
        "output_sha256": digest(output_path),
    }
    (args.out / "comparison-receipt.json").write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
