"""Audit the source ink against every offset of a viewport-fixed reservation."""

from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageFont

CROP_WIDTH = 1332
WORST_OFFSET = 252
CENTER_OFFSET = 126
RESERVATION = (1, 150, 485, 395)
BACKDROP = (86, 108, 133)
THRESHOLD = 16


def open_rgb(blob):
    return Image.open(BytesIO(blob)).convert("RGB")


def line_boxes(audit):
    return [(label, tuple(box)) for glyph in audit["glyphs"]
            for label, box in zip(glyph["copy"].split("\n"), glyph["visual_line_ink_bboxes"], strict=True)]


def lines_only_difference(old, new, boxes):
    """Count the edit and prove all changes occur in old/new moved ink rectangles."""
    delta = ImageChops.difference(open_rgb(old), open_rgb(new))
    changed = ImageChops.lighter(ImageChops.lighter(*delta.split()[:2]), delta.getchannel("B"))
    protected = changed.copy()
    for box in boxes:
        protected.paste(0, box)
    assert protected.getbbox() is None
    return {"changed_pixels": changed.width * changed.height - changed.histogram()[0],
            "outside_moved_ink_rectangles_pixels": 0, "allowed_edit_rectangles": boxes}


def viewport(image, offset, width, cover=True):
    crop = image.crop((offset, 0, offset + CROP_WIDTH, image.height))
    if cover:
        x1, y1, x2, y2 = RESERVATION
        ImageDraw.Draw(crop).rectangle((x1, y1, x2 - 1, y2 - 1), fill=BACKDROP)
    return crop.resize((width, round(crop.height * width / CROP_WIDTH)), Image.Resampling.LANCZOS)


def overlap_by_offset(line_deltas, width):
    totals = {}
    for offset in range(width - CROP_WIDTH + 1):
        counts = {}
        l, t, r, b = RESERVATION
        for words, line in line_deltas.items():
            occluded = line.crop((l + offset, t, r + offset, b))
            counts[words] = int(occluded.width * occluded.height - occluded.histogram()[0])
        totals[offset] = counts
    return totals


def strongest_channel(diff):
    red, green, blue = diff.split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def check_viewport(clean_blob, final_blob, audit):
    clean, final = open_rgb(clean_blob), open_rgb(final_blob)
    assert clean.size == final.size == (1584, 396)
    deltas = {}
    layers = {}
    for words, box in line_boxes(audit):
        layer = clean.copy()
        layer.paste(final.crop(box), box)
        layers[words] = layer
        deltas[words] = strongest_channel(ImageChops.difference(clean, layer))
    totals = overlap_by_offset(deltas, final.width)
    clear = [offset for offset, sums in totals.items() if not any(sums.values())]
    projected = {}
    for width in (320, 390):
        projected[width] = {}
        for offset in (CENTER_OFFSET, WORST_OFFSET):
            samples = {}
            background = viewport(clean, offset, width)
            for words, layer in layers.items():
                delta = strongest_channel(ImageChops.difference(background, viewport(layer, offset, width)))
                core = delta.point(lambda value: 255 if value >= THRESHOLD else 0)
                bounds = core.getbbox()
                samples[words] = {"box_xyxy": bounds,
                                  "height_px": bounds[3] - bounds[1] if bounds else 0,
                                  "core_pixels": core.histogram()[255]}
            projected[width][offset] = samples
    return {"crop_width": CROP_WIDTH, "tested_positions": len(totals), "passing_positions": len(clear),
            "safe_offset_limits": [clear[0], clear[-1]] if clear else None,
            "viewport_reservation_xyxy": RESERVATION, "sample_covered_ink": {s: totals[s] for s in (0, 126, 252)},
            "resampled_display_ink": projected, "resampled_display_mask_threshold": THRESHOLD}


def comparison(old, new, width, output):
    side_margin = 15
    a_width = width * 2 + side_margin * 3
    top = 56
    old_pic = viewport(open_rgb(old), WORST_OFFSET, width)
    new_pic = viewport(open_rgb(new), WORST_OFFSET, width)
    sheet = Image.new("RGB", (a_width, old_pic.height + top + 33), "#edf3f7")
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.truetype("DejaVuSans-Bold.ttf", 15)
    font = ImageFont.truetype("DejaVuSans.ttf", 13)
    draw.text((side_margin, 10), f"Alex Chen C · {width} px · viewport reservation stress at x = 252",
              font=title, fill="#173653")
    labels = ("Previous avatar-safe preview", "Editable preview · unified left alignment")
    for index, (label, picture) in enumerate(zip(labels, (old_pic, new_pic), strict=True)):
        left = side_margin + index * (width + side_margin)
        draw.text((left, 34), label, font=font, fill="#173653")
        sheet.paste(picture, (left, top))
    draw.text((side_margin, top + old_pic.height + 8),
              "Gray = simulated reserved area. Live direction remains unselected. Delivery HOLD.",
              font=font, fill="#425a70")
    sheet.save(output, quality=92, optimize=True)
