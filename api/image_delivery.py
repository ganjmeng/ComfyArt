"""Delivery checks on a finished image, shared by every skill that opts in.

A skill output row (bot/skill_output.OUTPUTS) that declares ``opaque: True``
marks its generate calls with ``opaque_output``. For those jobs the saved file
is an opaque RGB PNG (alpha flattened onto white), and a finished frame that is
full-frame random static is reported as a charged failure instead of placed.
"""
from __future__ import annotations

import io
import math

# Native pixels, every 8th one. Shrinking to 48px averages real static into a mild texture.
# On the full paid sheets (stride 8): noise flat 0.30–0.31, corr 0.59–0.60, neighbor mean ~45.
# The other paid outputs and the Lovart gold stay at flat >= 0.82 and corr >= 0.82.
# 96px crops of those same files still separate: noise flat <= 0.39, reviewable flat >= 0.57.
_NOISE_STRIDE = 8
_NOISE_FLAT_MAX = 0.48
_NOISE_CORR_MAX = 0.75
_NOISE_MEAN_MIN = 32.0


def image_noise_metrics(data: bytes) -> dict | None:
    """Neighbor stats at native resolution. None when the bytes are not an image.

    Samples every ``_NOISE_STRIDE`` pixel and compares it with the next native
    pixel, not with a resized average.
    """
    if not data or len(data) < 32:
        return None
    from PIL import Image

    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return None
    w, h = img.size
    raw = img.tobytes()
    stride = _NOISE_STRIDE
    diffs: list[int] = []
    flat = 0
    lag_a: list[float] = []
    lag_b: list[float] = []
    for y in range(0, h, stride):
        row = y * w
        for x in range(0, w - 2, stride):
            i = (row + x) * 3
            r, g, b = raw[i], raw[i + 1], raw[i + 2]
            r2, g2, b2 = raw[i + 3], raw[i + 4], raw[i + 5]
            d = abs(r - r2) + abs(g - g2) + abs(b - b2)
            diffs.append(d)
            if d < 18:
                flat += 1
            r3, g3, b3 = raw[i + 6], raw[i + 7], raw[i + 8]
            lag_a.append((0.3 * r) + (0.59 * g) + (0.11 * b))
            lag_b.append((0.3 * r3) + (0.59 * g3) + (0.11 * b3))
    if len(diffs) < 16 or len(lag_a) < 16:
        return None
    mean = sum(diffs) / len(diffs)
    flat_ratio = flat / len(diffs)
    mean_a = sum(lag_a) / len(lag_a)
    mean_b = sum(lag_b) / len(lag_b)
    var_a = sum((v - mean_a) ** 2 for v in lag_a)
    var_b = sum((v - mean_b) ** 2 for v in lag_b)
    if var_a <= 1 or var_b <= 1:
        return {"mean": mean, "flat": flat_ratio, "corr": 1.0, "samples": len(diffs)}
    corr = sum((a - mean_a) * (b - mean_b) for a, b in zip(lag_a, lag_b)) / ((var_a * var_b) ** 0.5)
    return {"mean": mean, "flat": flat_ratio, "corr": corr, "samples": len(diffs)}


def image_is_full_frame_noise(data: bytes) -> bool:
    """True only for a frame that is essentially random static.

    A flat sheet, a panel layout, or any image with neighboring pixels that
    still agree with each other stays reviewable. Empty bytes are not noise;
    the caller treats those as an empty result.
    """
    stats = image_noise_metrics(data)
    if not stats:
        return False
    return (
        stats["flat"] <= _NOISE_FLAT_MAX
        and abs(stats["corr"]) <= _NOISE_CORR_MAX
        and stats["mean"] >= _NOISE_MEAN_MIN
    )



def flatten_opaque(data: bytes) -> bytes:
    """Save an opaque RGB PNG. Any alpha channel is flattened onto white."""
    if not data:
        return data
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as img:
            # Any alpha channel becomes opaque RGB on white, including an
            # all-255 alpha that would otherwise stay RGBA.
            if img.mode in ("RGB", "L", "1"):
                return data
            if img.mode == "P" and "transparency" not in img.info:
                return data
            rgba = img.convert("RGBA")
            base = Image.new("RGB", rgba.size, (255, 255, 255))
            base.paste(rgba, mask=rgba.getchannel("A"))
    except Exception:
        return data
    buf = io.BytesIO()
    base.save(buf, format="PNG")
    return buf.getvalue()


RATIO_COVER = "ratio_cover"


def audit_cover_file(data: bytes, requested: tuple[int, int], *, save_format: str = "PNG") -> dict:
    """Fit an opted-in image after the shared ratio and minimum-size checks."""
    from PIL import Image
    from .skill_size import RATIO_MODE, audit_file, size_notice

    result = audit_file(data, requested, RATIO_MODE)
    result["mode"] = RATIO_COVER
    if not result["match"]:
        return result
    raw = result["provider_output"]
    w, h = raw["width"], raw["height"]
    target_w, target_h = requested
    if (w, h) == requested:
        return {**result, "crop_px": {"width": 0, "height": 0}}
    if w < target_w or h < target_h:
        notice = {
            "kind": "size",
            "zh": f"原图 {w}×{h} 不足以无放大地裁为 {target_w}×{target_h}，已按原图交付。",
            "en": f"The {w}×{h} image is too small to fit {target_w}×{target_h} without upscaling. Delivered as generated.",
        }
        return {**result, "match": False, "notice": notice, "error": f"{notice['zh']} / {notice['en']}"}

    scale = max(target_w / w, target_h / h)
    scaled_w = max(target_w, math.ceil(w * scale - 1e-9))
    scaled_h = max(target_h, math.ceil(h * scale - 1e-9))
    left, top = (scaled_w - target_w) // 2, (scaled_h - target_h) // 2
    output = io.BytesIO()
    try:
        with Image.open(io.BytesIO(data)) as image:
            if getattr(image, "is_animated", False):
                notice = {
                    "kind": "size",
                    "zh": "尺寸适配仅支持静态图，已按原图交付动画。",
                    "en": "Size fitting is available for still images. The animation was delivered as generated.",
                }
                return {**result, "match": False, "notice": notice, "error": f"{notice['zh']} / {notice['en']}"}
            scaled = image if (scaled_w, scaled_h) == image.size else image.resize(
                (scaled_w, scaled_h), Image.Resampling.LANCZOS
            )
            fitted = scaled.crop((left, top, left + target_w, top + target_h))
            if save_format == "JPEG" and fitted.mode not in ("RGB", "L"):
                fitted = fitted.convert("RGB")
            fitted.save(output, format=save_format)
    except (OSError, ValueError):
        notice = size_notice(requested, None)
        return {**result, "match": False, "read_error": True, "notice": notice,
                "error": f"{notice['zh']} / {notice['en']}"}
    return {
        **result,
        "delivered": {"width": target_w, "height": target_h},
        "crop_px": {"width": scaled_w - target_w, "height": scaled_h - target_h},
        "fitted": output.getvalue(),
    }


def _largest_hole(alpha) -> int | None:
    """Area of the largest enclosed 4-connected fully clear region, in pixels."""
    import re

    # Join overlapping clear spans in adjacent rows. Bound work on noisy masks
    # without downsampling away a narrow opening to the outside.
    clear = re.compile(b"\x00+")
    w, h = alpha.size
    pixels = alpha.tobytes()
    previous = []
    parents, areas = [], []

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    for y in range(h):
        row = pixels[y * w:(y + 1) * w]
        current = []
        cursor = 0
        for match in clear.finditer(row):
            left, right = match.span()
            i = len(parents)
            if i >= 100_000:
                return None
            parents.append(i)
            # A component touching the frame is exterior, even after a merge.
            areas.append(None if y in (0, h - 1) or left == 0 or right == w else right - left)
            while cursor < len(previous) and previous[cursor][1] <= left:
                cursor += 1
            j = cursor
            while j < len(previous) and previous[j][0] < right:
                other = root(previous[j][2])
                if other != i:
                    parents[other] = i
                    areas[i] = None if areas[i] is None or areas[other] is None else areas[i] + areas[other]
                j += 1
            current.append((left, right, i))
        previous = current
    return max((area for i, area in enumerate(areas) if parents[i] == i and area), default=0)


def alpha_geometry(data: bytes) -> dict | None:
    """Measure the delivered mask, never infer the subject or intent from it."""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        w, h = image.size
        if image.format != "PNG" or w * h > 4096**2 or max(w, h) > 16384 or image.is_animated:
            return None
        if "A" not in image.getbands() and "transparency" not in image.info:
            return {"status": "opaque"}
        alpha = (image if image.mode == "RGBA" else image.convert("RGBA")).getchannel("A")
    low, high = alpha.getextrema()
    if high == 0:
        return {"status": "empty"}
    if low == 255:
        return {"status": "opaque"}
    if low > 0 or high < 128:
        return {"status": "translucent"}
    x, y, right, bottom = alpha.point(lambda a: 255 if a >= 128 else 0).getbbox()
    result = {"status": "cutout", "bounds_px": [x, y, right - x, bottom - y],
              "width_pct": round(100 * (right - x) / w, 3), "height_pct": round(100 * (bottom - y) / h, 3)}
    hole = _largest_hole(alpha)
    if hole is not None:
        result["largest_hole_pct"] = round(100 * hole / (w * h), 3)
    return result
