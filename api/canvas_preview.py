"""Verified canvas crop readbacks and optional review hints in original pixel coordinates."""
import base64
import io

from PIL import Image


def read_crop_png(args: dict, reply: dict, image: str):
    """Return verified geometry and RGBA pixels only for a confirmed browser crop."""
    crop = args.get("crop")
    target = reply.get("id")
    if (not isinstance(crop, dict) or not isinstance(target, str) or not target.startswith("shape:")
            or args.get("ids") != [target] or not isinstance(image, str)):
        return None
    rect = {k: crop.get(k) for k in ("x", "y", "width", "height")}
    x, y, w, h = rect.values()
    sw, sh = reply.get("source_width"), reply.get("source_height")
    limit = args.get("max_px", 1024)
    if (not all(type(n) is int and 0 <= n < 2**53 for n in (x, y, w, h, sw, sh, limit))
            or min(w, h, limit) < 1 or x + w > sw or y + h > sh or reply.get("crop") != rect):
        return None
    # Match previewPixels in the browser, including Math.round on half pixels.
    scale = min(1, min(limit, 2048) / max(w, h))
    size = tuple(max(1, int(n * scale + 0.5)) for n in (w, h))
    if (reply.get("width"), reply.get("height")) != size:
        return None
    try:
        with Image.open(io.BytesIO(base64.b64decode(image, validate=True)), formats=["PNG"]) as png:
            if png.size != size or png.is_animated:
                return None
            return (target, sw, sh, x, y, w, h), png.convert("RGBA")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def _spans(active, dividers=None):
    """Bridge single-pixel gaps unless independently confirmed across the board."""
    import numpy as np

    isolated = active[:-2] & active[2:]
    if dividers is not None:
        isolated &= ~dividers[1:-1]
    active[1:-1] |= isolated
    edges = np.flatnonzero(np.diff(np.r_[False, active, False]))
    return [(int(a), int(b)) for a, b in edges.reshape(-1, 2) if b - a >= max(8, len(active) * .05)]


def _flat_lines(lines, tolerance, fraction):
    """Scan every line for narrow gutters, sampling only along its length."""
    import numpy as np

    sample = lines[:, ::max(1, lines.shape[1] // 160)]
    colors = np.median(sample, axis=1)
    similar = np.abs(sample - colors[:, None, :]).max(axis=2) <= tolerance
    return colors, similar.mean(axis=1) >= fraction


def _matte_tones(lines):
    import numpy as np

    colors, flat = _flat_lines(lines, 12, .98)
    if flat.all():
        # Flat edge-to-edge panels outvote their divider. Only interior
        # narrow bands with distinct neighbors can suggest a background.
        cuts = np.flatnonzero(np.abs(np.diff(colors, axis=0)).max(axis=1) > 22) + 1
        return [tone for a, b in zip(cuts, cuts[1:]) if 1 <= b - a <= len(lines) * .1
                for tone in colors[a:b]]
    return colors[flat]


def _pale_panel(row, previous, current):
    """Look between similarly sized siblings for one textured panel bounded by gutters."""
    start, end = previous
    left, right = current
    width = end - start
    tolerance = width * .15
    if abs(right - left - width) > tolerance or left - end < width - tolerance:
        return None
    _, flat = _flat_lines(row[:, end:left].transpose(1, 0, 2), 7, .95)
    runs = _spans(~flat)
    if len(runs) == 1:
        a, b = runs[0]
        if a >= 2 and len(flat) - b >= 2 and abs(b - a - width) <= tolerance:
            return end + a, end + b
    return None


def _flat_gutters(sample, offset):
    """Find repeated uniform rules, including gray on cream and white on pale art."""
    import numpy as np

    colors, flat = _flat_lines(sample, 12, .97)
    if flat.all() or flat.sum() < 2:
        return []
    # A rule can touch a plain margin. Split at tone changes within flat runs too.
    jumps = np.abs(np.diff(colors, axis=0)).max(axis=1) > 10
    edges = np.flatnonzero((flat[:-1] != flat[1:]) | (flat[:-1] & flat[1:] & jumps)) + 1
    gaps = []
    for a, b in zip(edges, edges[1:]):
        if not flat[a] or a < offset or b + offset > len(sample) or b - a > len(sample) * .05:
            continue
        tone = np.median(colors[a:b], axis=0)
        before = sample[a - offset].astype(np.int16)
        after = sample[b + offset - 1]
        if any((np.abs(side - tone).max(axis=1) > 10).mean() < .9 for side in (before, after)):
            continue
        # Resizing can leave an adjacent flat fringe on the same rule.
        if gaps and gaps[-1].stop == a:
            a = gaps.pop().start
        gaps.append(range(a, b))

    # Matching rules alone often decorate one continuous illustration.
    if not 2 <= len(gaps) <= 11:
        return []
    widths = [len(g) for g in gaps]
    tones = [np.median(colors[g.start:g.stop], axis=0) for g in gaps]
    if max(widths) > min(2 * min(widths), .05 * len(sample)) or np.ptp(tones, axis=0).max() > 12:
        return []
    return gaps


def _strip_boxes(pixels):
    """Recover repeated full-bleed gutters blended with the art during resizing."""
    import numpy as np

    def strips(lines):
        # Look for a pale ridge along almost the entire line.
        # Compare two pixels out so a divider can straddle two preview rows.
        sample = lines[:, ::max(1, lines.shape[1] // 160)]
        light = sample.min(axis=2).astype(np.int16)
        peak = light[2:-2] - np.maximum(light[:-4], light[4:])
        cuts = np.flatnonzero(((peak > 25) & (light[2:-2] >= 140)).mean(axis=1) >= .90) + 2
        if len(cuts) < 2:
            offset = max(2, round(len(sample) * .004))
            gaps = _flat_gutters(sample, offset)
            minimum = .2  # A flat rule may touch matching pale margins on both sides.
        else:
            offset, minimum = 2, .4
            gaps = np.split(cuts, np.flatnonzero(np.diff(cuts) > 1) + 1)
        if not 2 <= len(gaps) <= 11:
            return []
        # Paired rules on a continuous background are not panel boundaries.
        contrast = []
        for gap in gaps:
            before = sample[gap[0] - offset].astype(np.int16)
            after = sample[gap[-1] + offset]
            contrast.append((np.abs(before - after).max(axis=1) > 22).mean())
        if min(contrast) < minimum or (minimum < .4 and np.mean(contrast) < .4):
            return []
        starts = [0] + [int(g[-1]) + 1 for g in gaps]
        ends = [int(g[0]) for g in gaps] + [len(lines)]
        spans = list(zip(starts, ends))
        return spans if all(b - a >= max(8, .05 * len(lines)) for a, b in spans) else []

    rows = strips(pixels)
    cols = strips(pixels.transpose(1, 0, 2))
    if rows and cols:
        return []  # Ambiguous grid, not a strip.
    h, w = pixels.shape[:2]
    return [(0, a, w, b) for a, b in rows] or [(a, 0, b, h) for a, b in cols]


def _panel_boxes(image):
    """Suggest dense rectangular fields on a shared matte, never assume equal divisions."""
    import numpy as np

    if min(image.size) < 32:
        return []
    rgb = Image.new("RGB", image.size, "white")
    rgb.paste(image, mask=image.getchannel("A"))
    pixels = np.asarray(rgb)
    h, w = pixels.shape[:2]
    tones = [*_matte_tones(pixels), *_matte_tones(pixels.transpose(1, 0, 2))]
    if len(tones) < 2:
        return _strip_boxes(pixels)

    matte = np.median(tones, axis=0).astype(int)
    ink = np.zeros((h, w), dtype=bool)
    for channel, value in enumerate(matte):
        plane = pixels[:, :, channel]
        ink |= (plane < int(value) - 22) | (plane > int(value) + 22)

    # At small preview sizes a divider can shrink to one pixel. Trust a
    # clean line only when a perpendicular divider also crosses the board.
    rows, cols = ink.mean(axis=1), ink.mean(axis=0)
    horizontal, vertical = rows < .01, cols < .01

    def divides(density, lines):
        content = np.flatnonzero(density > .25)
        return len(content) > 1 and lines[content[0]:content[-1]].any()

    grid = divides(rows, horizontal) and divides(cols, vertical)
    boxes = []
    for top, bottom in _spans(rows > .1, horizontal if grid else None):
        row = ink[top:bottom]
        previous = None
        for left, right in _spans(row.mean(axis=0) > .25, vertical if grid else None):
            if row[:, left:right].mean() < .75:
                continue
            if previous is not None:
                panel = _pale_panel(pixels[top:bottom], previous, (left, right))
                if panel:
                    boxes.append((panel[0], top, panel[1], bottom))
            boxes.append((left, top, right, bottom))
            previous = (left, right)
    # A few decorative blocks on an otherwise sparse board are ambiguous.
    area = sum((r - l) * (b - t) for l, t, r, b in boxes)
    if len(boxes) < 2 or area < .15 * w * h:
        return _strip_boxes(pixels)
    return boxes if len(boxes) <= 12 else []


def panel_candidates(args, reply, png, *, required=True):
    sample = read_crop_png(args, reply, png)
    if sample is None:
        if required:
            raise ValueError("Unconfirmed crop for panel detection")
        return []
    (_, _, _, x, y, width, height), image = sample
    boxes = []
    for left, top, right, bottom in _panel_boxes(image):
        x0, x1 = (round(edge * width / image.width) for edge in (left, right))
        y0, y1 = (round(edge * height / image.height) for edge in (top, bottom))
        boxes.append(dict(x=x + x0, y=y + y0, width=x1 - x0, height=y1 - y0))
    return boxes


def panel_review(args, reply, *, required):
    """Offer hints on whole-source crops. Only explicit detection requires a valid readback."""
    images = reply.get("_images") or []
    if len(images) != 1:
        if required:
            raise ValueError("Expected one crop preview for panel detection")
        return {}
    boxes = panel_candidates(args, reply, images[0].get("data"), required=required)
    if not boxes:
        return {"panel_candidates": []} if required else {}
    return {
        "panel_candidates": boxes,
        "panel_review": (
            "Check these estimates visually. For a placement comparison, use contact_sheet=true "
            "with 2–6 full panel_candidates as tile_crops and repeat this shape id once per tile. "
            "Use the same boxes twice, adding tile_ratio only on the second call."
        ),
    }
