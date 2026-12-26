import asyncio
import base64
import csv
import hashlib
import io
import json
import logging
import math
import re
import unicodedata
import zlib
from datetime import date
from functools import lru_cache
from html.parser import HTMLParser
from itertools import combinations, islice, zip_longest
from pathlib import Path
from threading import Lock
from typing import NamedTuple
from urllib.parse import parse_qs, unquote, urlsplit

from PIL import Image, ImageChops, ImageFilter, ImageStat

from .._common import view_path
from ..auto_models import UnregisteredModel, choose, dense_typography_choice, load_table, named_or_none, note, registered, relabel_agent_filled_choice, skill_pin, skill_pin_reason, table_runtime_fallback_choice, tool_feature
from ...bot.guide import IMAGE_PROMPT_RULES
from ..gif_image import choice as gif_choice, ensure_args as ensure_gif_args, requests_gif, still_block
from ..svg_image import block_reason as svg_block, choice as svg_choice, ensure_args as ensure_svg_args, requests_svg
from ..mcp_commands import BrowserReplyUncertain, submit_command
from ..wavespeed import compact_models, grouped_models, load_config, model_details
from ._context import BOT_CHAT_ID, MCP_EXTERNAL, PROJECT
from .bot_tools import maybe_ask_run_approval

log = logging.getLogger("comfyart")
WAIT_MAX_S = 170
SLOW_S = 90.0
# #1148: a size lock cannot check ±1% when the catalog did not load. Keep the unlocked pick.
_RATIO_UNVERIFIED_EN = "catalog unavailable, ratio not verified"

_ALIGN = {"type": "string", "enum": ["left", "center", "right"],
          "description": "Align lines within the text box. Set an explicit width for columns. Use right for prices."}
_FONT = {"type": "string", "minLength": 1, "description": "Font family or comma-separated stack. Unavailable fonts may fall back."}
_TEXT_STROKE = {"type": "string", "description": "Native text outline color (#RRGGBB), or an empty string to clear. Width follows font size."}
_LETTER_SPACING = {"type": "number", "minimum": -20, "description": "Tracking in px. Use 0 to reset. Preserve the text without inserting spaces."}
_LINE_HEIGHT = {"type": "number", "minimum": 0.5, "description": "Unitless line spacing relative to font size. Defaults to 1.3 on creation."}
_ID = {"type": "string", "description": "shape id exactly as get_canvas returns it, e.g. shape:abc"}
_IDS = {"type": "array", "items": {"type": "string"}}
_POINT = {"type": "number"}
_REGION = {"x": _POINT, "y": _POINT, "width": _POINT, "height": _POINT}
_PLACE = {
    "frame": {"type": "string", "description": "frame id to place the result inside"},
    "near": {"type": "string", "description": "shape id to place the result next to"},
}


_MODEL_AUTO = {"type": "string", "description": "Only when the user named a model; otherwise omit it and Auto picks "
               "by task type (the result's model_choice says which and why)."}


def _schema(properties: dict, required: list[str] = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


_CROP_RECT = {
    "x": {"type": "integer", "minimum": 0}, "y": {"type": "integer", "minimum": 0},
    "width": {"type": "integer", "minimum": 1}, "height": {"type": "integer", "minimum": 1},
}

_IMAGE_EDGES = ("left", "top", "right", "bottom")
_IMAGE_BOUNDS = _schema({e: {"type": "number", "minimum": 0, "maximum": 1} for e in _IMAGE_EDGES}, _IMAGE_EDGES)

_SKILL_IMAGE = _schema({"id": {"type": "string"}, "path": {"type": "string"}}, ["id", "path"])

_REQUIRED_TEXT = {"type": "array", "minItems": 1, "maxItems": 12, "uniqueItems": True,
                  "items": {"type": "string", "minLength": 1, "maxLength": 128}}

_NAV_IDS = {"type": "array", "minItems": 1, "maxItems": 12, "uniqueItems": True,
            "items": {"type": "string", "pattern": r"^\S{1,128}$"}}

_GRADIENT_TYPES = ("linear", "radial")
_VECTOR_KINDS = ("rect", "ellipse", "polygon", "star")
_ARROW_COORD = {"type": "number", "minimum": -100000, "maximum": 100000}
_ARROW_FIELDS = {
    "end_x": _ARROW_COORD, "end_y": _ARROW_COORD,
    "bend": {"type": "number", "description": "Signed midpoint offset in px along the unit normal (-dy, dx), at most half the endpoint distance in magnitude. Default 0."},
    "stroke_width": {"type": "number", "minimum": 1, "maximum": 64, "description": "Arrow stroke in px. Default 4."},
}
_GRADIENT_SHAPE_FIELDS = ("kind", "frame", "x", "y", "width", "height", "gradient")
_GRADIENT_HEX = r"^#(?:[0-9A-Fa-f]{3,4}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$"
_MAX_GRADIENT_STOPS = 16
_GRADIENT = _schema({
    "type": {"type": "string", "enum": list(_GRADIENT_TYPES)},
    "angle": {"type": "number", "minimum": -360, "maximum": 360,
              "description": "Linear direction in degrees. 0 goes left to right, 90 top to bottom (default)."},
    "stops": {"type": "array", "minItems": 2, "maxItems": _MAX_GRADIENT_STOPS,
              "items": _schema({
                  "offset": {"type": "number", "minimum": 0, "maximum": 1},
                  "color": {"type": "string", "pattern": _GRADIENT_HEX,
                            "description": "Hex color, including #RGBA or #RRGGBBAA for alpha."},
              }, ["offset", "color"])},
}, ["type", "stops"])


def _validate_arrow(args: dict) -> None:
    if args.get("kind") != "arrow":
        if args.keys() & _ARROW_FIELDS.keys():
            raise ValueError("end_x, end_y, bend and stroke_width require kind=arrow")
        return
    if args.keys() - _ARROW_FIELDS.keys() - {"kind", "frame", "x", "y", "stroke"}:
        raise ValueError("arrow accepts only kind, frame, x, y, end_x, end_y, bend, stroke and stroke_width")
    if not isinstance(args.get("frame"), str) or not re.fullmatch(r"shape:[^\s]+", args["frame"]):
        raise ValueError("arrow requires a frame id from get_canvas")
    for key in ("x", "y", "end_x", "end_y"):
        value = args.get(key)
        if type(value) not in (int, float) or not -100000 <= value <= 100000:
            raise ValueError(f"arrow {key} must be a number from -100000 to 100000")
    length = math.hypot(args["end_x"] - args["x"], args["end_y"] - args["y"])
    if length < 4:
        raise ValueError("arrow endpoints must be at least 4 px apart")
    bend = args.get("bend", 0)
    if type(bend) not in (int, float) or not abs(bend) <= length / 2:
        raise ValueError("arrow bend magnitude must be at most half the endpoint distance")
    stroke = args.get("stroke", "#333333")
    if not isinstance(stroke, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", stroke):
        raise ValueError("arrow stroke must be a #RRGGBB color")
    width = args.get("stroke_width", 4)
    if type(width) not in (int, float) or not 1 <= width <= 64:
        raise ValueError("arrow stroke_width must be a number from 1 to 64")


def _validate_gradient(gradient: object) -> None:
    if not isinstance(gradient, dict) or gradient.keys() - {"type", "angle", "stops"}:
        raise ValueError("gradient must be an object with type, stops and optional angle")
    if gradient.get("type") not in _GRADIENT_TYPES:
        raise ValueError("gradient.type must be linear or radial")
    if "angle" in gradient:
        angle = gradient["angle"]
        if type(angle) not in (int, float) or not -360 <= angle <= 360:
            raise ValueError("gradient.angle must be a number from -360 to 360")
    stops = gradient.get("stops")
    if not isinstance(stops, list) or not 2 <= len(stops) <= _MAX_GRADIENT_STOPS:
        raise ValueError(f"gradient.stops must contain 2 to {_MAX_GRADIENT_STOPS} stops")
    for stop in stops:
        if not isinstance(stop, dict) or stop.keys() != {"offset", "color"}:
            raise ValueError("each gradient stop must have an offset and color")
        offset, color = stop["offset"], stop["color"]
        if type(offset) not in (int, float) or not 0 <= offset <= 1:
            raise ValueError("gradient stop offset must be a number from 0 to 1")
        if not isinstance(color, str) or not re.fullmatch(_GRADIENT_HEX, color):
            raise ValueError("gradient stop color must be a hex color such as #11223300")


def _validate_text_style(args: dict) -> None:
    if "align" in args and args["align"] not in _ALIGN["enum"]:
        raise ValueError("align must be left, center or right")
    if "text_stroke" in args:
        stroke = args["text_stroke"]
        if not isinstance(stroke, str) or (stroke and not re.fullmatch(r"#[0-9a-fA-F]{6}", stroke)):
            raise ValueError("text_stroke must be #RRGGBB or an empty string")
    if "font" in args and (not isinstance(args["font"], str) or not re.search(r"""[^\s,'"]""", args["font"])):
        raise ValueError("font must be a non-empty family name")
    if "letter_spacing" in args:
        spacing = args["letter_spacing"]
        if type(spacing) not in (int, float) or not -20 <= spacing < float("inf"):
            raise ValueError("letter_spacing must be a finite number of at least -20 px")
    if "line_height" in args:
        line = args["line_height"]
        if type(line) not in (int, float) or not 0.5 <= line < float("inf"):
            raise ValueError("line_height must be a finite multiplier of at least 0.5")
    if "font_weight" not in args:
        return
    weight = args["font_weight"]
    if type(weight) not in (int, float) or not 1 <= weight <= 1000 or weight % 1 != 0:
        raise ValueError("font_weight must be an integer from 1 to 1000")


def _preview_rgba(image: Image.Image) -> Image.Image:
    if image.mode not in ("I;16", "I"):
        return image.convert("RGBA")
    # Pillow clips grayscale PNG samples above 255 on direct conversion.
    # Test the original sample against tRNS, including adjacent shades that
    # round to the same display value.
    key = image.info.get("transparency")
    samples = image.convert("I")
    gray = samples.point([(n + 128) // 257 for n in range(65536)], "L")
    gray.info.pop("transparency", None)
    rgba = gray.convert("RGBA")
    if isinstance(key, int) and 0 <= key < 65536:
        alpha = [255] * 65536
        alpha[key] = 0
        rgba.putalpha(samples.point(alpha, "L"))
    return rgba


def _precise_gray(image: Image.Image) -> bytes | None:
    if image.mode in ("I;16", "I"):
        raw = (image if image.mode == "I;16" else image.convert("I;16")).tobytes()
        # Values lifted from 8 bits are exactly n * 257 (equal high/low
        # bytes). Keep those comparable to equivalent RGBA previews.
        if raw[::2] != raw[1::2]:
            return raw
    return None


def _crop_digest(image: Image.Image, rgba: Image.Image) -> bytes:
    # Do not confirm an exact match based on the rounded thumbnail channels.
    if raw := _precise_gray(image):
        digest = hashlib.sha256(b"gray16")
        digest.update(raw)
        digest.update(rgba.getchannel("A").tobytes())
        return digest.digest()
    return hashlib.sha256(rgba.tobytes()).digest()


def _crop_difference(first, current, crop):
    """Measure decoded samples before color conversion, compositing or sheet scaling."""
    (a, a16), (b, b16) = first, current
    # RGBA.getbbox() can ignore RGB changes when the alpha difference is zero.
    delta = Image.new("L", a.size)
    for channel in "RGBA":
        diff = ImageChops.difference(a.getchannel(channel), b.getchannel(channel))
        delta = ImageChops.lighter(delta, diff)
    if a16 or b16:
        # Compare both bytes, even for adjacent grays rounded to the same 8-bit value.
        for i in (0, 1):
            left = Image.frombytes("L", a.size, a16[i::2]) if a16 else a.getchannel("R")
            right = Image.frombytes("L", b.size, b16[i::2]) if b16 else b.getchannel("R")
            delta = ImageChops.lighter(delta, ImageChops.difference(left, right))
    box = delta.getbbox()
    if not box:
        return {"pixels_match_first": True}
    x, y, r, bottom = box
    return {"pixels_match_first": False,
            "pixel_diff_count": delta.width * delta.height - delta.histogram()[0],
            "pixel_diff_bounds": {"x": crop["x"] + x, "y": crop["y"] + y, "width": r - x, "height": bottom - y}}


def _preview_srgb(rgba: Image.Image, mode: str) -> Image.Image:
    """Normalize tagged previews before applying an sRGB background or simulation."""
    profile = rgba.info.get("icc_profile")
    if not isinstance(profile, bytes) or not profile:
        return rgba
    from ..bot_media import _planner_srgb
    source = rgba.getchannel("R") if mode in ("L", "LA", "I;16", "I") else rgba
    rgb = _planner_srgb(source, profile)
    rgb.putalpha(rgba.getchannel("A"))
    rgb.info.pop("icc_profile", None)
    return rgb


def _linear_srgb(v):
    return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4


_LINEAR_CHANNEL = tuple(_linear_srgb(code / 255) for code in range(256))


def _mean_luminance(rgb):
    # Channel histograms give the exact mean without iterating over pixels in Python.
    counts = rgb.histogram()
    total = sum(weight * sum(count * value for count, value in zip(counts[start:start + 256], _LINEAR_CHANNEL))
                for start, weight in ((0, .2126), (256, .7152), (512, .0722)))
    return round(total / (rgb.width * rgb.height), 4)


def _compose_sheet(previews, columns, side, sizes, tile_info, whole_width=None, background=None, rows=None):
    images = []
    baseline = None
    matches = {}
    for i, (shape_id, data) in enumerate(previews):
        with Image.open(io.BytesIO(base64.b64decode(data, validate=True)), formats=["PNG"]) as image:
            if sizes and image.size != sizes[i]:
                raise ValueError(f"Unexpected tile size for {shape_id}, expected {sizes[i]}")
            if not sizes and max(image.size) > side - 4:
                raise ValueError("Canvas preview exceeded its requested size")
            tile = _preview_rgba(image)
            target = tile.size
            if whole_width:
                # Use confirmed source proportions to avoid rounding twice on tall previews.
                # For freeform shapes only the assembled PNG has a known aspect ratio.
                info = tile_info[i]
                w, h = info.get("source_width", tile.width), info.get("source_height", tile.height)
                if whole_width > min(w, tile.width):
                    raise ValueError(f"Reduce tile_width to avoid enlarging {shape_id}")
                if abs(tile.width * h - tile.height * w) > max(w, h):
                    w, h = tile.size  # A transformed placement can differ from its source.
                target = _tile_size(w, h, whole_width)
                if target[1] > tile.height:
                    raise ValueError(f"Preview too short for {shape_id}. Increase max_px or reduce tile_width")
            # Preserve the raw crop comparison even if different inks map to the same sRGB.
            crop = tile_info[i].get("crop")
            if (crop and "source_width" in tile_info[i]
                    and tile.size == target == (crop["width"], crop["height"])):
                if i == 0:
                    baseline = (tile, _precise_gray(image))
                elif baseline is not None and tile.size == baseline[0].size:
                    matches[i] = _crop_difference(baseline, (tile, _precise_gray(image)), crop)
            tile = _preview_srgb(tile, image.mode)
            if background:
                # Composite on the chosen background before shrinking. Keep gutters neutral
                # and compare source pixels independently above.
                tile = Image.alpha_composite(Image.new("RGBA", tile.size, background), tile)
            if tile.size != target:
                tile = tile.resize(target, Image.Resampling.LANCZOS)
            images.append(tile)

    if whole_width:
        sizes = [tile.size for tile in images]
        rows = _tile_rows(sizes, columns, side)

    # max_px is a ceiling. Keep the grid and two-pixel gutters, without
    # stretching small detail crops or changing whole-image sheet dimensions.
    cell_w = cell_h = side
    if sizes or "crop" in tile_info[0]:
        cell_w = max(image.width for image in images) + 4
        cell_h = max(image.height for image in images) + 4
    if rows is None:
        rows = [(columns, cell_h)] * math.ceil(len(images) / columns)
    width = max(count for count, _ in rows) * cell_w
    sheet = Image.new("RGB", (width, sum(height for _, height in rows)), "#e5e5e5")
    slots = []
    top = 0
    for count, height in rows:
        left = (width - count * cell_w) // 2
        slots.extend((left + col * cell_w, top, height) for col in range(count))
        top += height
    tiles = []
    first_visible = {}
    for i, ((shape_id, _), image) in enumerate(zip(previews, images)):
        left, top, height = slots[i]
        x = left + (cell_w - image.width) // 2
        y = top + (height - image.height) // 2
        sheet.paste(image, (x, y), image)
        tile = {"x": x, "y": y, "width": image.width, "height": image.height, **tile_info[i]}
        # Measure the final tile, including alpha compositing, but not its padding.
        with sheet.crop((x, y, x + image.width, y + image.height)) as visible:
            tile["mean_luminance"] = _mean_luminance(visible)
            # Distinct sources can converge at delivery size or on a particular background.
            key = (visible.size, hashlib.sha256(visible.tobytes()).digest())
            first = first_visible.setdefault(key, i + 1)
            if first != i + 1:
                tile["same_preview_as"] = first
        if shape_id is not None:
            tile["id"] = shape_id
        if i in matches:
            tile.update(matches[i])
        tiles.append(tile)
        image.close()
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")
    return {"width": sheet.width, "height": sheet.height, "tiles": tiles,
            **({"tile_background": background} if background else {}),
            "_images": [{"data": base64.b64encode(buffer.getvalue()).decode("ascii"), "mime": "image/png"}]}


def _tile_size(w, h, width):
    if max(w, h) >= 2**53 or width > w:
        raise ValueError("Use safe integer crop dimensions and do not enlarge the source crop")
    # Keep the same order of operations as previewPixels for landscape crops.
    return width, max(1, int(h * (width / w) + 0.5))


def _tile_rows(sizes, columns, limit):
    """Return (column slots, padded height) for each row in input order."""
    count = len(sizes)
    max_columns = min(count, limit // (sizes[0][0] + 4))
    heights = [h + 4 for _, h in sizes]
    max_rows = limit // max(heights)
    if max_rows * max_columns >= count:
        # Keep a sequence together when wrapping would strand its last tile.
        if count % columns == 1 and max_columns == count:
            return [(count, max(heights))]
        columns = min(max(columns, math.ceil(count / max_rows)), max_columns)
        return [(columns, max(heights))] * math.ceil(count / columns)

    # At most six tiles, so there are only 32 ways to break between tiles.
    # Prefer fewer rows, then the shortest sheet without reducing tile width.
    for n in range(math.ceil(count / max_columns), count + 1):
        best = None
        best_height = limit + 1
        for breaks in combinations(range(1, count), n - 1):
            bounds = (0, *breaks, count)
            rows = [(b - a, max(heights[a:b])) for a, b in zip(bounds, bounds[1:])]
            height = sum(h for _, h in rows)
            if height < best_height and all(slots <= max_columns for slots, _ in rows):
                best, best_height = rows, height
        if best:
            return best
    raise ValueError(f"Contact sheet cannot fit within {limit}px. Use fewer tiles or reduce tile_width.")



def crop_measurements(sw, sh, x, y, width, height):
    """Measure a validated crop in source pixels, independent of preview scaling."""
    return {
        "crop_area_percent": round(100 * width * height / (sw * sh), 4),
        "crop_margins_px": {"left": x, "top": y, "right": sw - x - width, "bottom": sh - y - height},
    }


def _preview_size(w, h, limit):
    # Match previewPixels in the browser, including Math.round on half pixels.
    scale = min(1, min(limit, 2048) / max(w, h))
    return tuple(max(1, int(n * scale + 0.5)) for n in (w, h))


def _crop_geometry(args, reply):
    crop = args.get("crop")
    if not isinstance(crop, dict):
        return None
    rect = {k: crop.get(k) for k in ("x", "y", "width", "height")}
    x, y, w, h = rect.values()
    sw, sh = reply.get("source_width"), reply.get("source_height")
    limit = args.get("max_px", 1024)
    if (not all(type(n) is int and 0 <= n < 2**53 for n in (x, y, w, h, sw, sh, limit))
            or min(w, h, limit) < 1 or x + w > sw or y + h > sh or reply.get("crop") != rect):
        return None
    if (not all(type(v) is int for v in reply["crop"].values())
            or any(type(reply.get(k)) is not int for k in ("width", "height"))):
        return None
    size = _preview_size(w, h, limit)
    if (reply.get("width"), reply.get("height")) != size:
        return None
    return (sw, sh, x, y, w, h), size


def read_crop_pixels(args: dict, reply: dict, image: str, *, fingerprint=False):
    """Validate source geometry and preview PNG. Fingerprint only full-resolution pixels."""
    sample = _crop_geometry(args, reply)
    if not sample or not isinstance(image, str):
        return None
    geometry, size = sample
    try:
        with Image.open(io.BytesIO(base64.b64decode(image, validate=True)), formats=["PNG"]) as png:
            if png.size != size:
                return None
            png.load()
            digest = _crop_digest(png, _preview_rgba(png)) if fingerprint and size == geometry[-2:] else None
            return geometry, digest
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def _check_skill_crop(args: dict, reply: dict):
    sample = read_crop_pixels(args, reply, reply.get("png"))
    if not sample:
        raise ValueError("Unconfirmed skill image crop. Refresh the editor and check source coordinates.")
    (sw, sh, x, y, w, h), _ = sample
    if "contrast_against" in args["crop"]:
        margins = reply.get("contrast_margins_px", False)
        if margins is not None and not (
            isinstance(margins, dict) and margins.keys() == {"left", "right", "top", "bottom"}
            and all(type(n) is int and n >= 0 for n in margins.values())
            and margins["left"] + margins["right"] < w and margins["top"] + margins["bottom"] < h
        ):
            raise ValueError("Missing or invalid contrast margins for the requested skill image crop")
    # Placement uses the same decoded source as the preview, not the
    # downsampled PNG or the dimensions encoded before EXIF rotation.
    return {
        **crop_measurements(sw, sh, x, y, w, h),
        "source_bounds": {"left": x / sw, "top": y / sh, "right": (x + w) / sw, "bottom": (y + h) / sh},
    }


def _tile_source(shape_id, reply, crop):
    info = {"crop": crop} if crop else {}
    sw, sh = reply.get("source_width"), reply.get("source_height")
    if reply.get("id") != shape_id or not all(type(n) is int and 0 < n < 2**53 for n in (sw, sh)):
        return info
    if crop:
        if crop["x"] + crop["width"] > sw or crop["y"] + crop["height"] > sh:
            return info
        info.update(crop_measurements(sw, sh, **crop))
    return dict(info, source_width=sw, source_height=sh)


def _chat_image_url(source: str) -> str:
    from ..bot_turns import loose_src_map

    if MCP_EXTERNAL.get():
        raise ValueError("Use a chat image id only in its chat")
    url = loose_src_map(BOT_CHAT_ID.get() or "", images_only=True, history=True).get(source, "")
    if not url.startswith("/api/view?") or not parse_qs(urlsplit(url).query).get("filename"):
        raise ValueError("No matching image upload in this chat")
    return url


def _skill_image_ref(ref):
    return (isinstance(ref, dict) and set(ref) == {"id", "path"}
            and all(isinstance(v, str) and v.strip() for v in ref.values()))


def _tile_background(args):
    if "tile_background" not in args:
        return None
    color = args["tile_background"]
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
        raise ValueError("Use tile_background #RRGGBB on a contact sheet")
    return color.lower()


def _sheet_sources(args):
    if "skill_images" in args:
        refs = args["skill_images"]
        if (set(args) - {"skill_images", "max_px", "tile_width", "tile_background"}
                or not isinstance(refs, list) or not 2 <= len(refs) <= 6
                or not all(_skill_image_ref(r) for r in refs)
                or len({(r["id"], r["path"]) for r in refs}) != len(refs)):
            raise ValueError("Use 2–6 distinct skill_images with id and path, without ids or crops")
        return [None] * len(refs), refs, None

    ids = args.get("ids")
    ref = args.get("skill_image")
    if "skill_image" in args:
        if not _skill_image_ref(ref) or "tile_crops" not in args:
            raise ValueError("Preview a skill_image alone or give {id, path} and tile_crops starting with its crop")
    # Only the first id may name an upload. Resolve it once before any tile
    # is rendered, and send its local URL to that single editor command only.
    upload = (ids[0] if isinstance(ids, list) and ids and "tile_crops" in args
              and isinstance(ids[0], str) and re.fullmatch(r"loose:[0-9]+", ids[0]) else None)
    if (set(args) - {"ids", "max_px", "tile_crops", "tile_width", "skill_image", "tile_background"} or not isinstance(ids, list)
            or not 2 <= len(ids) + int(ref is not None) <= 6
            or not all(isinstance(i, str) and re.fullmatch(r"shape:\S+", i) for i in (ids[1:] if upload else ids))
            or ("tile_crops" not in args and len(set(ids)) != len(ids))):
        raise ValueError("Use 2–6 distinct contact sheet tiles, including any skill image, without crop")
    if ref is not None:
        return [None, *ids], [ref] + [None] * len(ids), upload
    return ids, [None] * len(ids), upload


async def _contact_sheet(args, timeout):
    background = _tile_background(args)
    ids, refs, upload = _sheet_sources(args)
    crops = args.get("tile_crops")
    if "tile_crops" in args:
        if not isinstance(crops, list) or len(crops) != len(ids):
            raise ValueError("Supply one tile_crops rectangle per tile, skill image first if present")
        for rect in crops:
            if (not isinstance(rect, dict) or rect.keys() != _CROP_RECT.keys()
                    or any(type(v) is not int or v < _CROP_RECT[k]["minimum"] for k, v in rect.items())):
                raise ValueError("Invalid tile_crops rectangle")
        regions = {(sid, *(rect[k] for k in _CROP_RECT)) for sid, rect in zip(ids, crops)}
        if len(regions) != len(ids):
            raise ValueError("Use distinct regions for repeated shape ids")
    limit = args.get("max_px", 1024)
    if type(limit) is not int or limit < 128:
        raise ValueError("A contact sheet needs max_px of at least 128")
    columns = 2 if len(ids) <= 4 else 3
    limit = min(limit, 2048)
    sizes = None
    whole_width = None
    rows = None
    if "tile_width" in args:
        # The planner downsamples the entire sheet. Fit the grid to its
        # actual budget first so the requested width survives that step.
        if not MCP_EXTERNAL.get():
            from ..bot_media import PLANNER_LONG_EDGE
            limit = min(limit, PLANNER_LONG_EDGE)
        width = args["tile_width"]
        if type(width) is not int or not 1 <= width <= limit - 4:
            raise ValueError(f"Use a positive integer tile_width up to {limit - 4}px to allow a 4px gutter")
        if crops:
            sizes = [_tile_size(c["width"], c["height"], width) for c in crops]
            rows = _tile_rows(sizes, columns, limit)
        else:
            whole_width = width
    # Whole shapes have unknown proportions until the editor returns their previews.
    side = limit if whole_width else limit // columns
    previews = []
    tile_info = []
    confirmed_sizes = []
    attached = _chat_image_url(upload) if upload else None
    # Share one command budget. Do not silently drop a failed tile or shift later positions.
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    for i, (shape_id, ref) in enumerate(zip(ids, refs)):
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise ValueError("Contact sheet timed out. Review fewer items together.")
        options = {"skill_image": ref} if shape_id is None else {"ids": [shape_id]}
        if upload and shape_id == upload:
            options["_attached_image"] = attached
        options["max_px"] = max(sizes[i]) if sizes else side - 4
        if crops:
            options["crop"] = crops[i]
        reply = await submit_command("view_canvas", options, PROJECT.get(), remaining, chat=BOT_CHAT_ID.get())
        # Whole previews may omit source metadata, but must not contradict the requested tile.
        if not crops and (reply.get("id") not in (None, shape_id) or reply.get("crop") is not None):
            raise ValueError(f"Unexpected preview for {shape_id}: expected the whole shape")
        if crops and (reply.get("id") != shape_id or reply.get("crop") != crops[i]):
            raise ValueError(f"Unconfirmed crop for {shape_id}")
        if not reply.get("png"):
            raise ValueError(f"No preview for {shape_id}")
        info = _tile_source(shape_id, reply, crops[i] if crops else None)
        if ref is not None:
            if reply.get("skill_image") != ref or "source_width" not in info:
                raise ValueError("Unconfirmed skill image in contact sheet")
            info["skill_image"] = ref
            if not crops:
                size = _preview_size(info["source_width"], info["source_height"], options["max_px"])
                if (any(type(reply.get(k)) is not int for k in ("width", "height"))
                        or (reply["width"], reply["height"]) != size):
                    raise ValueError("Unconfirmed skill image preview dimensions")
                confirmed_sizes.append(size)
        elif "skill_image" in reply:
            raise ValueError("Unexpected skill image for a selected shape")
        if crops and (refs[0] is not None or upload):
            sample = _crop_geometry(options, reply)
            if not sample or not isinstance(reply["png"], str):
                raise ValueError("Unconfirmed contact sheet crop dimensions")
            confirmed_sizes.append(sample[1])  # Check the PNG when composing, decoding only once.
        previews.append((shape_id, reply["png"]))
        tile_info.append(info)
    return await asyncio.to_thread(
        _compose_sheet, previews, columns, side, sizes or confirmed_sizes, tile_info, whole_width, background, rows,
    )


# Machado, Oliveira & Fernandes (2009), severity 1.0, linear sRGB.
# https://www.inf.ufrgs.br/~oliveira/pubs_files/CVD_Simulation/CVD_Simulation.html
_VISION = {
    "protanopia": ((.152286, 1.052583, -.204868), (.114503, .786281, .099216), (-.003882, -.048116, 1.051998)),
    "deuteranopia": ((.367322, .860646, -.227968), (.280085, .672501, .047413), (-.011820, .042940, .968881)),
    "tritanopia": ((1.255528, -.076749, -.178779), (-.078411, .930809, .147602), (.004733, .691367, .303900)),
}


@lru_cache(maxsize=len(_VISION) + 1)
def _vision_filter(mode: str) -> ImageFilter.Color3DLUT:
    """Interpolate a bounded sRGB lookup table. Cache coefficients, never user pixels."""
    # Compute relative luminance in linear sRGB. Applying luma weights
    # directly to encoded channels can invent contrast in saturated artwork.
    matrix = ((.2126, .7152, .0722),) * 3 if mode == "luminance" else _VISION[mode]

    def encode(v):
        v = min(1., max(0., v))
        return 12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055

    def transform(red, green, blue):
        r, g, b = _linear_srgb(red), _linear_srgb(green), _linear_srgb(blue)
        return tuple(encode(x*r + y*g + z*b) for x, y, z in matrix)

    return ImageFilter.Color3DLUT.generate(33, transform)


_MIN_THUMBNAIL = 16
_MAX_THUMBNAIL = 512


class ThumbnailRequest(NamedTuple):
    field: str
    limit: int
    gray: bool
    only: bool
    background: str | None
    glare: bool
    vision: str | None
    spread: str | None
    sampling: str | None = None
    squint: bool = False
    insets: dict[str, int] | None = None
    overlays: list[dict[str, int]] | None = None

    def covered_boxes(self, size):
        """Host UI bounds in final preview pixels. Never change the source."""
        w, h = size
        if self.overlays:
            boxes = [(r["x"], r["y"], r["x"] + r["width"], r["y"] + r["height"]) for r in self.overlays]
            if w != self.limit or any(x2 > w or y2 > h for _, _, x2, y2 in boxes):
                raise ValueError(f"thumbnail_overlays must fit the preview ({w}x{h}) at the exact requested width.")
            # Overlapping controls count only once when checking for visible artwork.
            visible = Image.new("1", size, 1)
            for box in boxes:
                visible.paste(0, box)
            if not visible.getbbox():
                raise ValueError("thumbnail_overlays must leave some of the preview visible.")
            return boxes
        if not self.insets:
            return []
        left, top, right, bottom = (self.insets.get(k, 0) for k in ("left", "top", "right", "bottom"))
        if w != self.limit or left + right >= w or top + bottom >= h:
            raise ValueError(f"thumbnail_insets need the requested width and a visible interior. "
                             f"Preview is {w}x{h}. Check max_px and the specified edges.")
        bands = [(0, 0, left, h), (0, 0, w, top), (w - right, 0, w, h), (0, h - bottom, w, h)]
        return [box for box in bands if box[2] > box[0] and box[3] > box[1]]

    @property
    def requires_opaque(self) -> bool:
        return bool(self.background or self.glare or self.vision or self.spread or self.sampling or self.squint)

    def matches_pixels(self, image: Image.Image) -> bool:
        """Check visible evidence, including neutral RGB and indexed legacy previews."""
        if not self.gray and not self.requires_opaque and not self.insets and not self.overlays:
            return True
        rgba = _preview_rgba(image)
        for box in self.covered_boxes(rgba.size):
            if rgba.crop(box).getextrema() != ((128, 128),) * 3 + ((255, 255),):
                return False
        alpha = rgba.getchannel("A")
        if self.requires_opaque and alpha.getextrema()[0] != 255:
            return False
        if self.gray or self.spread:
            red, green, blue, _ = _preview_srgb(rgba, image.mode).split()
            # Ignore hidden colors only at zero alpha. Taking the minimum keeps
            # even a one-code channel difference at a translucent edge.
            for channel in (red, blue):
                if ImageChops.darker(ImageChops.difference(channel, green), alpha).getbbox():
                    return False
        return True


def thumbnail_request(args: dict) -> ThumbnailRequest | None:
    """Use the same size and color mode for rendering and preview reuse."""
    only = args.get("thumbnail_only", False)
    if type(only) is not bool:
        raise ValueError("thumbnail_only must be a boolean")
    glare = args.get("thumbnail_glare", False)
    if type(glare) is not bool or (glare and not only):
        raise ValueError("Use boolean thumbnail_glare with thumbnail_only=true")
    gray = args.get("thumbnail_grayscale", False)
    if type(gray) is not bool:
        raise ValueError("thumbnail_grayscale must be a boolean")
    vision = args.get("thumbnail_vision")
    if "thumbnail_vision" in args and (not isinstance(vision, str) or vision not in _VISION
                                      or not only or gray or glare):
        raise ValueError("Use thumbnail_vision protanopia, deuteranopia or tritanopia with "
                         "thumbnail_only=true and without glare or grayscale")
    spread = args.get("thumbnail_spread")
    if "thumbnail_spread" in args and (spread not in ("dark", "light") or not only or gray or glare or vision):
        raise ValueError("Use thumbnail_spread dark or light with thumbnail_only=true, "
                         "without grayscale, glare or vision simulation")
    sampling = args.get("thumbnail_sampling")
    if "thumbnail_sampling" in args and (sampling != ("bilinear" if only else "compare")
                                         or gray or glare or vision or spread):
        raise ValueError("Use thumbnail_sampling bilinear with thumbnail_only=true or compare without "
                         "thumbnail_only. Do not combine with other simulations or grayscale.")
    squint = args.get("thumbnail_squint", False)
    if type(squint) is not bool or (squint and (not only or glare or spread or sampling or vision)):
        raise ValueError("Use boolean thumbnail_squint with thumbnail_only=true and no other simulation")
    insets = args.get("thumbnail_insets")
    if "thumbnail_insets" in args:
        if (not only or "thumbnail_width" not in args or gray or glare or vision or spread or sampling or squint
                or not isinstance(insets, dict) or set(insets) - {"left", "top", "right", "bottom"}
                or not all(type(v) is int and 0 <= v <= 2048 for v in insets.values()) or not any(insets.values())):
            raise ValueError("Use thumbnail_insets with thumbnail_width and thumbnail_only=true. "
                             "Specify nonnegative integer edge sizes, at least one positive, without other simulations.")
        insets = dict(sorted(insets.items()))
    overlays = args.get("thumbnail_overlays")
    if "thumbnail_overlays" in args:
        if (not only or "thumbnail_width" not in args or gray or glare or vision or spread or sampling or squint or insets
                or not isinstance(overlays, list) or not 1 <= len(overlays) <= 8
                or any(not isinstance(r, dict) or r.keys() != {"x", "y", "width", "height"}
                       or any(type(v) is not int or not (0 if k in ("x", "y") else 1) <= v <= 2048
                              for k, v in r.items()) for r in overlays)):
            raise ValueError("Use thumbnail_overlays with thumbnail_width and thumbnail_only=true. "
                             "Specify 1–8 integer x/y/width/height rectangles without other simulations.")
        overlays = [dict(sorted(r.items())) for r in overlays]
    background = args.get("thumbnail_background")
    if "thumbnail_background" in args:
        ids = args.get("ids")
        upload = (isinstance(ids, list) and len(ids) == 1 and isinstance(ids[0], str)
                  and re.fullmatch(r"loose:[0-9]+", ids[0]))
        if ((not only and sampling != "compare")
                or not isinstance(background, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", background)
                or not (upload or isinstance(args.get("skill_image"), dict))):
            raise ValueError("Use thumbnail_background #RRGGBB with thumbnail_only=true or thumbnail_sampling=compare "
                             "on a skill_image or one loose:N")
        background = background.lower()
    if "thumbnail_px" not in args and "thumbnail_width" not in args:
        if only:
            raise ValueError("thumbnail_only requires thumbnail_width or thumbnail_px")
        if sampling:
            raise ValueError("thumbnail_sampling requires thumbnail_width or thumbnail_px")
        if gray:
            raise ValueError("thumbnail_grayscale requires thumbnail_width or thumbnail_px")
        return None
    if "thumbnail_px" in args and "thumbnail_width" in args:
        raise ValueError("Choose thumbnail_px or thumbnail_width, not both")
    field = "thumbnail_width" if "thumbnail_width" in args else "thumbnail_px"
    limit = args[field]
    if type(limit) is not int or not _MIN_THUMBNAIL <= limit <= _MAX_THUMBNAIL:
        raise ValueError(f"{field} must be an integer from {_MIN_THUMBNAIL} to {_MAX_THUMBNAIL}")
    if "crop" in args or args.get("contact_sheet"):
        raise ValueError(f"Use {field} on a whole preview without crop or contact_sheet")
    return ThumbnailRequest(field, limit, gray, only, background, glare, vision, spread, sampling, squint, insets, overlays)


def _preview_palette(data: str, colors: list[str]) -> dict:
    """Measure the returned PNG before planner JPEG conversion, without resizing it."""
    import sys

    raw = base64.b64decode(data, validate=True)
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as image:
        if max(image.size) > 2048 or image.is_animated:
            raise ValueError("Use one static PNG preview up to 2048 px")
        if raw[24] > 8 or "icc_profile" in image.info:
            return {"unverified": "High bit depth or ICC profile. Inspect in a color-managed viewer."}
        rgba = image.convert("RGBA")
    exact = {color: 0 for color in colors}
    opaque = rgba.getchannel("A").histogram()[255]
    result = {"width": rgba.width, "height": rgba.height, "opaque_pixels": opaque, "exact_pixels": exact}
    histogram = rgba.getcolors(4096)
    if histogram is not None:
        # On flat artwork a prominent unlisted ink can explain a missing swatch.
        other = 0
        for count, (r, g, b, alpha) in histogram:
            if alpha != 255:
                continue
            color = f"#{r:02x}{g:02x}{b:02x}"
            if color in exact:
                exact[color] = count
            elif count > other:
                other = count
                result["largest_other"] = {"color": color, "pixels": count}
    elif opaque:
        # Gradients can contain millions of colors. Count only requested RGBA
        # samples in bounded strips instead of materializing a full histogram.
        targets = {int.from_bytes(bytes.fromhex(c[1:] + "ff"), sys.byteorder): c for c in colors}
        for y in range(0, rgba.height, 128):
            strip = rgba.crop((0, y, rgba.width, min(y + 128, rgba.height)))
            for pixel in memoryview(strip.tobytes()).cast("I"):
                if pixel in targets:
                    exact[targets[pixel]] += 1
    return result


def _glare_channel(code: int) -> int:
    # Add ambient white equal to 5% of peak white in linear light and renormalize.
    # Even black ends above the sRGB encoding curve's linear segment.
    washed = (_LINEAR_CHANNEL[code] + 0.05) / 1.05
    return round(255 * (1.055 * washed ** (1 / 2.4) - 0.055))


def _thumbnail_png(small):
    buffer = io.BytesIO()
    small.save(buffer, format="PNG")
    return {"data": base64.b64encode(buffer.getvalue()).decode("ascii"), "mime": "image/png"}


def _sampling_comparison(normal, stress):
    """Locate a sampling-sensitive patch, without inferring the cause of a difference."""
    delta = ImageChops.difference(normal.convert("RGB"), stress.convert("RGB"))
    w, h = delta.size
    cols, rows = min(8, w), min(8, h)
    peak, box = 0.0, None
    for y in range(rows):
        for x in range(cols):
            region = [x * w // cols, y * h // rows, (x + 1) * w // cols, (y + 1) * h // rows]
            score = sum(ImageStat.Stat(delta.crop(region)).mean) / 3
            if score > peak:
                peak, box = score, region
    info = {"width": w, "height": h, "sampling": "compare",
            "peak_box_px": box, "peak_rgb_mae": round(peak, 5)}
    normal.info.clear()
    stress.info.clear()
    return info, [_thumbnail_png(normal), _thumbnail_png(stress)]


def _review_thumbnail(data: str, request: ThumbnailRequest):
    """Downsample the assembled preview, never a separate canvas read or source asset."""
    by_width = request.field == "thumbnail_width"
    limit, only, grayscale = request.limit, request.only, request.gray
    background, glare, vision = request.background, request.glare, request.vision
    with Image.open(io.BytesIO(base64.b64decode(data, validate=True)), formats=["PNG"]) as image:
        if max(image.size) > 2048:
            raise ValueError("Canvas preview exceeded the 2048px limit")
        if not only and not grayscale and not request.sampling and (image.width if by_width else max(image.size)) <= limit:
            return None
        # Convert indexed PNGs before scaling so they also get antialiasing.
        small = _preview_srgb(_preview_rgba(image), image.mode)
        if background:
            # Simulate the actual placement before resampling or discarding alpha in the planner JPEG.
            small = Image.alpha_composite(Image.new("RGBA", image.size, background), small)
        if request.requires_opaque and small.getextrema()[3][0] != 255:
            raise ValueError("Thumbnail glare, spread, sampling, squint or vision simulation needs an opaque design. Include the intended background first.")
        # Measure luminance before resampling. Mixing encoded RGB first can
        # outline equal-luminance lettering that should disappear in grayscale.
        if request.spread or grayscale:
            small = small.filter(_vision_filter("luminance"))
        height = image.height if by_width else limit
        if by_width and not MCP_EXTERNAL.get():
            # The planner caps every image, including the second image beside an overview.
            from ..bot_media import PLANNER_LONG_EDGE
            height = min(height, PLANNER_LONG_EDGE)
        if request.sampling:
            # Use the same rounding as thumbnail(), but sample the source only once.
            # resize(BILINEAR) widens the filter when reducing, hiding aliasing.
            target = Image.new("1", small.size)
            target.thumbnail((limit, height), Image.Resampling.NEAREST)
            if target.size == small.size:
                raise ValueError("thumbnail_sampling needs a larger preview. Increase max_px or reduce thumbnail size.")
            stress = small.transform(target.size, Image.Transform.EXTENT, (0, 0, *small.size),
                                     resample=Image.Resampling.BILINEAR)
            if request.sampling == "compare":
                small.thumbnail((limit, height), Image.Resampling.LANCZOS)
                info, pair = _sampling_comparison(small, stress)
                if background:
                    info["background"] = background
                return info, pair
            small = stress
        else:
            small.thumbnail((limit, height), Image.Resampling.LANCZOS)
        info = {"width": small.width, "height": small.height}
        if request.sampling:
            info["sampling"] = request.sampling
        if background:
            info["background"] = background
        for box in request.covered_boxes(small.size):
            small.paste("#808080", box)
        if request.insets:
            info["insets"] = request.insets
        if request.overlays:
            info["overlays"] = request.overlays
        if request.spread:
            # One pixel at the viewing size, independent of the source resolution.
            kernel = ImageFilter.MinFilter if request.spread == "dark" else ImageFilter.MaxFilter
            small = small.convert("L").filter(kernel(3))
            info["spread"] = request.spread
        if vision:
            small = small.convert("RGB").filter(_vision_filter(vision))
            info["vision"] = vision
        if glare:
            small = small.convert("RGB").point([_glare_channel(i) for i in range(256)] * 3)
            info["glare"] = True
        if request.squint:
            # Soften at the actual viewing size, independent of source resolution.
            radius = max(1, min(small.size) / 40)
            small = small.convert("RGB").filter(ImageFilter.GaussianBlur(radius))
            info["squint"] = True
        if grayscale:
            small = small.convert("LA")  # Keep alpha, including at antialiased edges.
            info["grayscale"] = True
        if only:
            small.info.clear()  # A first read should carry pixels alone, even at native size.
        return info, _thumbnail_png(small)


def _distinct_shape_ids(ids) -> bool:
    return (isinstance(ids, list)
            and all(isinstance(i, str) and i.startswith("shape:") and i[6:].strip() for i in ids)
            and len(set(ids)) == len(ids))


def _confirmed_frame_search(frames: list[str], result: dict, field: str) -> bool:
    # An older editor ignores the search and returns frame previews, not a negative search.
    hits = result.get(field)
    return bool(result.get("page") and not result.get("truncated") and "next_offset" not in result
                and isinstance(hits, list) and len(hits) == len(frames)
                and all(isinstance(hit, dict) and hit.get("frame") == frame
                        and _distinct_shape_ids(hit.get("ids")) for frame, hit in zip(frames, hits)))


def _valid_copy_terms(terms) -> bool:
    return (isinstance(terms, list) and 1 <= len(terms) <= 12
            and all(isinstance(t, str) and t.strip() and len(t.encode("utf-16-le")) <= 256 for t in terms)
            and len(set(terms)) == len(terms))


def _confirmed_text_coverage(args, result):
    rows, terms, frames = result.get("text_coverage"), args["required_text"], args["ids"]
    if (not result.get("page") or result.get("truncated") or "next_offset" in result
            or result.get("required_text") != terms or not isinstance(rows, list) or len(rows) != len(frames)):
        return False
    width = args.get("preview_width")
    if width is not None and (type(result.get("preview_width")) is not int or result["preview_width"] != width):
        return False
    for frame, row in zip(frames, rows):
        if not isinstance(row, dict) or row.get("frame") != frame:
            return False
        for key in ("exact", "partial"):
            counts = row.get(key)
            if (not isinstance(counts, list) or len(counts) != len(terms)
                    or not all(type(n) is int and n >= 0 for n in counts)):
                return False
        if width is not None:
            sizes = row.get("font_px")
            if not isinstance(sizes, list) or len(sizes) != len(terms):
                return False
            for count, size in zip(row["exact"], sizes):
                if count == 0:
                    if size is not None:
                        return False
                elif type(size) not in (int, float) or not 0 < size < math.inf:
                    return False
    return True


def _rank_copy_cues(rows):
    """Rank queried whole labels by minimum nominal size, keeping ties in query order."""
    # Count frames, not layers. An embedded mention elsewhere also rules out uniqueness.
    mentions = [sum(row["exact"][i] + row["partial"][i] > 0 for row in rows)
                for i in range(len(rows[0]["exact"]))]
    for row in rows:
        sizes = row["font_px"]
        ranked = sorted((i for i, n in enumerate(row["exact"]) if n), key=sizes.__getitem__, reverse=True)
        yield {**row, "only_here": [i for i in ranked if mentions[i] == 1],
               "also_elsewhere": [i for i in ranked if mentions[i] > 1]}


def _confirmed_font_sizes(width, result):
    if type(result.get("preview_width")) is not int or result["preview_width"] != width:
        return False
    for hit in result["text_hits"]:
        sizes = hit.get("font_px")
        if not isinstance(sizes, dict) or set(sizes) != set(hit["ids"]):
            return False
        if any(type(v) not in (int, float) or not 0 < v < math.inf for v in sizes.values()):
            return False
        if "single_line_shortfall_px" in hit:
            gaps = hit["single_line_shortfall_px"]
            if (not isinstance(gaps, dict) or not gaps or not gaps.keys() <= sizes.keys()
                    or any(type(v) not in (int, float) or not 0 <= v < math.inf for v in gaps.values())):
                return False
        if "nearest_edge" in hit:
            edge = hit["nearest_edge"]
            if (not isinstance(edge, dict) or edge.keys() != {"id", "side", "gap_px"}
                    or edge["id"] not in hit["ids"] or edge["side"] not in ("left", "top", "right", "bottom")
                    or type(edge["gap_px"]) not in (int, float) or not -math.inf < edge["gap_px"] < math.inf):
                return False
    return True


def _confirmed_text_comparison(args: dict, result: dict) -> bool:
    ids, layers = args.get("ids"), result.get("shapes")
    if not (isinstance(ids, list) and ids and isinstance(layers, list) and len(layers) == len(ids)
            and result.get("page") and result.get("text_source") == args["compare_text_to"]):
        return False
    for sid, layer in zip(ids, layers):
        if not isinstance(layer, dict) or layer.get("id") != sid or layer.get("type") != "ca-text":
            return False
        match, offset = layer.get("text_matches"), layer.get("first_difference")
        if match is True and "first_difference" not in layer:
            continue
        if match is not False or type(offset) is not int or offset < 0:
            return False
    return True


_ROW_DIRECTIONS = ("horizontal", "vertical", "vertical_left", "vertical_right")


def _text_rows(ids: list[str], scene: dict, *, direction: str = "horizontal") -> dict:
    """Group selected text boxes by page position without relying on creation order."""
    shapes = scene.get("shapes")
    if (not scene.get("page") or scene.get("truncated") or "next_offset" in scene
            or not isinstance(shapes, list) or len(shapes) != len(ids)):
        raise ValueError("Cannot group an incomplete selection. Check page and ids.")
    remaining = set(ids)
    frame = None
    for shape in shapes:
        if not isinstance(shape, dict) or not isinstance(shape.get("id"), str) or shape["id"] not in remaining:
            raise ValueError("Expected each requested text layer exactly once")
        remaining.remove(shape["id"])
        parent, text = shape.get("frame"), shape.get("name")
        if not isinstance(parent, str) or not parent.strip() or (frame and parent != frame):
            raise ValueError("Select text layers directly inside the same frame")
        frame = parent
        if (shape.get("type") != "ca-text" or shape.get("text_truncated")
                or not isinstance(text, str) or not text.strip() or text.splitlines() != [text]):
            raise ValueError("Use short, single-line text layers. Read longer copy with text_offset.")
        if (not all(type(shape.get(k)) is int for k in ("x", "y", "width", "height"))
                or shape["width"] <= 0 or shape["height"] <= 1):
            raise ValueError("Text bounds unavailable. Wait for layout before checking rows.")

    # A vertical record is one stack, e.g. label above time. Group on the
    # cross-axis and keep page coordinates intact for later visual checks.
    vertical = direction != "horizontal"
    edge = direction in ("vertical_left", "vertical_right")
    across, along, extent = ("x", "y", "width") if vertical else ("y", "x", "height")

    def position(shape):
        if edge:
            return shape["x"] + (shape["width"] if direction == "vertical_right" else 0)
        return shape[across] + shape[extent] / 2

    rows = []
    for shape in sorted(shapes, key=lambda s: (position(s), s[along], s["id"])):
        pos = position(shape)
        # Anchor to the first cell so small offsets cannot join adjacent records.
        # Page coordinates and widths round independently. Permit one pixel
        # of drift for a shared edge, regardless of the label's width.
        if not rows or pos - anchor > (1 if edge else min(span, shape[extent]) / 2):
            rows.append([])
            anchor, span = pos, shape[extent]
        rows[-1].append({"id": shape["id"], "text": shape["name"], "x": shape["x"], "y": shape["y"]})
    for row in rows:
        row.sort(key=lambda cell: (cell[along], cell[across], cell["id"]))
    return {"page": scene["page"], "frame": frame, "text_rows": rows}


async def _read_skill_csv(ref: dict) -> tuple[str, bool]:
    """Join a bounded source before parsing. Page boundaries can fall inside quoted fields."""
    parts = []
    total = None
    offset = 0
    for _ in range(8):
        page = await TOOLS["skill"]["handler"]({"action": "read", "id": ref["id"], "path": ref["path"],
                                               "offset": offset, "limit": 3000})
        text = page.get("content") if isinstance(page, dict) else None
        size = page.get("total_chars") if isinstance(page, dict) else None
        if (not isinstance(text, str) or not 0 < len(text) <= 3000
                or page.get("id") != ref["id"] or page.get("path") != ref["path"]
                or type(page.get("offset")) is not int or page["offset"] != offset
                or type(size) is not int or not 0 < size <= 12000 or (total is not None and total != size)):
            raise ValueError("Expected consistent CSV pages from one installed file (up to 12000 UTF-16 units)")
        total = size
        units = len(text.encode("utf-16-le")) // 2
        offset += units
        more = offset < total
        cursor = page.get("next_offset", -1)
        if (units > 3000 or offset > total or page.get("has_more") is not more
                or (more and (type(cursor) is not int or cursor != offset))
                or (not more and cursor is not None)):
            raise ValueError("Incomplete CSV page. Check the source and read it again.")
        parts.append(text)
        if not more:
            return "".join(parts), len(parts) > 1
    raise ValueError("CSV exceeds eight read pages. Read the full source and use expected_rows.")


async def _skill_csv_data(ref: dict, *, header: list[str] | None = None,
                          keep_header: bool = False) -> tuple[list[list[str]], str]:
    """Use a complete installed file as the source, never a model-transcribed subset."""
    if (not isinstance(ref, dict) or ref.keys() != {"id", "path", "has_header"}
            or type(ref["has_header"]) is not bool
            or not all(isinstance(v, str) and v and v == v.strip() for v in (ref["id"], ref["path"]))
            or not ref["path"].lower().endswith(".csv") or "\\" in ref["path"]
            or any(p in ("", ".", "..") for p in ref["path"].split("/"))):
        raise ValueError("Use expected_csv with installed skill id, relative CSV path and boolean has_header")
    if keep_header and not ref["has_header"]:
        raise ValueError("Use check_table_header with has_header=true")
    text, paged = await _read_skill_csv(ref)
    # No file revision is exposed by the editor. Confirm a paged read before using it.
    if paged and text != (await _read_skill_csv(ref))[0]:
        raise ValueError("CSV changed during paging. Recheck the source before delivery.")
    try:
        rows = list(csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True))
    except csv.Error as exc:
        raise ValueError("Invalid CSV quoting") from exc
    if not rows or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("Use a rectangular CSV without blank rows")
    if header is not None and (not ref["has_header"] or rows[0] != header):
        raise ValueError("Use has_header=true and CSV columns id followed by copy_languages in order")
    data = rows[1:] if ref["has_header"] and not keep_header else rows
    return data, hashlib.sha256(text.encode()).hexdigest()


def _review_decimal(number: str) -> str:
    whole, _, fraction = number.replace(",", ".").replace("−", "-").partition(".")
    digits = whole.lstrip("+-0") or "0"
    sign = "-" if whole.startswith("-") else ""
    return sign + digits + "." + fraction.rstrip("0")


class _OfflineActions(HTMLParser):
    """Find controls worth inspecting before handing off a script-free page.

    Source hints only. Do not evaluate scripts, load URLs or echo authored attributes.
    """

    CDATA_CONTENT_ELEMENTS = ("script", "style", "textarea", "title", "iframe")

    def __init__(self):
        super().__init__()
        self.controls = []
        self.targets = {}
        self.anchors = {}
        # Track only the outermost barrier and nesting of the same tag.
        self.barrier = None
        self.depth = 0
        self.templates = 0
        self.dialog_form = False

    def handle_endtag(self, tag):
        if tag == "template":
            self.templates = max(0, self.templates - 1)
        elif not self.templates:
            if tag == self.barrier:
                self.depth -= 1
                if not self.depth:
                    self.barrier = None
            if tag == "form":
                self.dialog_form = False

    def handle_starttag(self, tag, attrs):
        if tag == "template":
            self.templates += 1
        if self.templates:
            return
        a = {k: v or "" for k, v in attrs}
        # A fragment scroll does not open a popover or modal. Native commands
        # still resolve by element type. Browsers can reveal until-found content.
        hidden = "hidden" in a and a["hidden"].lower() != "until-found"
        blocked = hidden or "popover" in a or (tag == "dialog" and "open" not in a)
        if tag == self.barrier:
            self.depth += 1
        elif not self.barrier and blocked and tag not in {
                "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
                "meta", "param", "source", "track", "wbr"}:
            self.barrier, self.depth = tag, 1
        visible = not (blocked or self.barrier)
        if key := a.get("id"):
            # Ambiguous ids need inspection even if the first match works.
            kinds = {"fragment"} if visible else set()
            if tag == "dialog":
                kinds.add("dialog")
            if "popover" in a:
                kinds.add("popover")
            self.targets[key] = set() if key in self.targets else kinds
        if tag == "a" and a.get("name"):
            self.anchors.setdefault(a["name"], visible)
        if tag == "form":
            self.dialog_form = a.get("method", "").lower() == "dialog"
            return
        if "hidden" in a or "inert" in a or a.get("aria-disabled", "").lower() == "true":
            return
        if tag in ("button", "input"):
            kind = a.get("type", "").lower()
            if ("disabled" in a or kind == "reset"
                    or (tag == "input" and kind not in ("button", "submit", "image"))):
                return
            command = a.get("command", "").lower()
            if tag == "button" and a.get("commandfor") and command in {
                    "show-modal", "close", "request-close", "show-popover", "hide-popover", "toggle-popover"}:
                mode = "popover" if command.endswith("-popover") else "dialog"
                self.controls.append((self.getpos(), mode, a["commandfor"]))
                return
            if a.get("popovertarget"):
                self.controls.append((self.getpos(), "popover", a["popovertarget"]))
                return
            if (kind != "button" and (a.get("formmethod", "").lower() == "dialog"
                    or (self.dialog_form and "formmethod" not in a and "form" not in a))):
                return
            reason = "button_or_submit"
        elif tag in ("a", "area") and ("href" in a or "xlink:href" in a):
            href = a.get("href", a.get("xlink:href", ""))
            href = href.strip().replace("\t", "").replace("\n", "").replace("\r", "")
            if href not in ("", "#") and not href.lower().startswith("javascript:"):
                if href.startswith("#") and ":~:" not in href:
                    self.controls.append((self.getpos(), "fragment", href[1:]))
                return
            reason = "script_or_placeholder_link"
        elif tag not in ("summary", "label", "select", "textarea") and (
                "onclick" in a or a.get("role", "").lower() in ("button", "link")):
            reason = "check_native_action"
        else:
            return
        self.controls.append((self.getpos(), reason, None))

    def review(self):
        # Resolve forward references after parsing. Only locations and fixed
        # reason codes may leave the scanner, never authored ids or URLs.
        count, examples = 0, []
        for (line, column), reason, key in self.controls:
            if reason == "fragment":
                decoded = unquote(key)
                reachable = decoded.lower() == "top"
                for candidate in (key, decoded):
                    if candidate in self.targets:
                        reachable = "fragment" in self.targets[candidate]
                        break
                    if candidate in self.anchors:
                        reachable = self.anchors[candidate]
                        break
                if reachable:
                    continue
                reason = "check_fragment_target"
            elif key is not None:
                if reason in self.targets.get(key, ()):
                    continue
                reason = "check_" + reason + "_target"
            count += 1
            if len(examples) < 8:
                examples.append({"line": line, "column": column + 1, "reason": reason})
        if count:
            return {"count": count, "examples": examples}


def _offline_action_review(source):
    if not isinstance(source, str) or len(source) > 512_000:
        return {"scan": "unavailable"}
    scanner = _OfflineActions()
    try:
        scanner.feed(source)
        scanner.close()
    except (AssertionError, ValueError):
        # A source diagnostic must not turn an existing placement into a failed tool call.
        return {"scan": "unavailable"}
    return scanner.review()


def _currency_review(data: list[list[str]]) -> dict:
    """Locate source rows to reread, without inferring a currency or quoting private copy."""
    # Symbols cover all scripts. Match a limited set of common codes too, so
    # ordinary three-letter words and month abbreviations aren't price markers.
    codes = re.compile(r"(?<![A-Za-z])(?:USD|CAD|AUD|NZD|SGD|HKD|TWD|JPY|CNY|EUR|GBP|INR|KRW|CHF)(?![A-Za-z])")

    def markers(text: str) -> set[str]:
        text = unicodedata.normalize("NFKC", text)
        if not any(c.isdecimal() for c in text):
            return set()
        return set(codes.findall(text)) | {c for c in text if unicodedata.category(c) == "Sc"}

    def normalized(token: str) -> str:
        # Only remove a punctuation group separator when the decimal mark
        # disambiguates it or there are multiple groups. NFKC folds narrow NBSP.
        token = token.replace(" ", "")
        if "," in token and "." in token:
            token = token.replace("," if token.rfind(".") > token.rfind(",") else ".", "")
        elif token.count(",") > 1 or token.count(".") > 1:
            token = token.replace(",", "").replace(".", "")
        elif re.fullmatch(r"[+−-]?[0-9]{1,3}[.,][0-9]{3}", token):
            # 1,000 can mean one or a thousand. Never silently equate it to 1.
            return "ambiguous:" + token
        value = _review_decimal(token)
        return "0." if value == "-0." else value

    # Compare prices within unambiguous portions or model numbers. Never
    # infer a match from translated names, proximity across items or row order.
    measure = re.compile(r"(?<![A-Za-z0-9.,])([0-9]+(?:[.,][0-9]+)?)\s*(mL|ml|L|kg|g)(?![A-Za-z])")
    model = re.compile(r"(?<![A-Za-z0-9])([A-Z]{1,8}-?[0-9]{1,8}[A-Z]?)(?![A-Za-z0-9])")

    def label(text: str) -> str:
        keys = [_review_decimal(n) + u.replace("ml", "mL") for n, u in measure.findall(text)]
        keys.extend(model.findall(text))
        return keys[0] if len(keys) == 1 else ""

    # A slash can separate two prices or introduce a billing period. Match
    # the period on the original line, without changing the item boundaries.
    rate = re.compile(
        r"[ \t]*(?:(?:/|(?:per|par)\b)[ \t]*(?:(?P<day>day|jour|天|日)|(?P<week>week|wk|semaine|周)"
        r"|(?P<month>month|mois|mo|月)|(?P<year>year|yr|an|année|年))\b|每(?P<zh>[天日周月年])\b)",
        re.IGNORECASE,
    )
    prefix = re.compile(r"每([天日周月年])[ \t]*$")
    periods = {"天": "day", "日": "day", "周": "week", "月": "month", "年": "year"}

    def billing_period(text: str, start: int, end: int) -> str:
        suffix = rate.match(text, end)
        if suffix:
            return periods[suffix["zh"]] if suffix["zh"] else suffix.lastgroup or ""
        before = prefix.search(text, max(0, start - 16), start)
        return periods[before[1]] if before else ""

    # Keep qualifiers attached to their amount even if translated entries move.
    # Do not pick up a later sentence about people or total capacity.
    basis_after = re.compile(
        r"[ \t]*(?:(?P<person>(?:/|(?:per|par)\b)[ \t]*(?:person(?:ne)?\b|人\b)|每人)"
        r"|(?P<total>(?:au[ \t]+)?total\b|合计|总价)(?=[ \t]*(?:\Z|[.,;!?·•/|。；、)\r\n])))",
        re.IGNORECASE,
    )
    basis_before = re.compile(
        r"(?:(?P<person>每人|\b(?:per[ \t]+person|par[ \t]+personne))"
        r"|(?P<total>合计|总价|\btotal(?:[ \t]+price)?))[ \t]*:?[ \t]*\Z", re.IGNORECASE,
    )

    def price_basis(text: str, start: int, end: int) -> str:
        match = basis_after.match(text, end) or basis_before.search(text, max(0, start - 32), start)
        return match.lastgroup if match and match.lastgroup else ""

    # Match only a standalone price label in this entry. "Order now" or
    # "shipping was" in ordinary copy cannot establish a promotion.
    offer = re.compile(
        r"(?P<original>was|original price|regular price|ancien prix|prix initial|auparavant|原价)"
        r"|(?P<current>now|sale price|current price|nouveau prix|prix réduit|maintenant|现价|活动价|促销价)",
        re.IGNORECASE,
    )

    def amounts(text: str, marker: str) -> tuple[
        list[str], dict[str, list[str]], list[tuple[str, str]], list[tuple[str, str, str]]
    ]:
        unit = re.escape(marker)
        if marker.isalpha():
            unit = rf"(?<![A-Za-z]){unit}(?![A-Za-z])"
        # Consume the whole price before testing adjacency to the marker.
        number = (r"([+−-]?(?:[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|"
                  r"[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]+)?|"
                  r"[0-9]{1,3}(?: [0-9]{3})+(?:[.,][0-9]+)?|[0-9]+(?:[.,][0-9]+)?))")
        # Do not consume the digits of a model like A12 or SKU-12 in SKU-12 USD 10 as a price.
        price = re.compile(
            rf"{unit}\s*{number}(?![0-9]|[.,][0-9])|(?<![A-Za-z0-9.,])(?<![A-Za-z]-){number}\s*{unit}(?![+−-]?[0-9])"
        )
        values, by_label, rates, bases = [], {}, [], []
        text = unicodedata.normalize("NFKC", text)
        for segment in re.finditer(r"[^/|;·•\n]+", text):
            part = segment[0]
            matches = list(price.finditer(part))
            found = [normalized(m[1] or m[2]) for m in matches]
            values.extend(found)
            previous_end = 0
            for m, value in zip(matches, found):
                start, end = segment.start() + m.start(), segment.start() + m.end()
                period = billing_period(text, start, end)
                label_text = " ".join(part[previous_end:m.start()].split()).strip(" ,:–—-")
                previous_end = m.end()
                if role := offer.fullmatch(label_text):
                    bases.append((value, period, role.lastgroup or ""))
                if basis := price_basis(text, start, end):
                    bases.append((value, period, basis))
                if period:
                    rates.append((value, period))
            if len(matches) == 1:
                m = matches[0]
                key = label(part[:m.start()] + " " + part[m.end():])
                if key:
                    by_label.setdefault(key, []).append(found[0])
        return sorted(values), {k: sorted(v) for k, v in by_label.items()}, sorted(rates), sorted(bases)

    def compare(cells: list[str], units: set[str]) -> str:
        reason = ""
        for marker in units:
            source, labels, rates, bases = amounts(cells[0], marker)
            for cell in cells[1:]:
                target, other, translated_rates, translated_bases = amounts(cell, marker)
                if source != target:
                    return "different_amounts"
                if len(source) > 1 and labels.keys() == other.keys() and labels != other:
                    reason = "different_price_pairs"
                elif rates != translated_rates and not reason:
                    reason = "different_billing_periods"
                elif bases != translated_bases and not reason:
                    reason = "different_price_basis"
        return reason

    rows = []
    for index, row in enumerate(data, 1):
        signs = [markers(cell) for cell in row[1:]]  # Skip the element id.
        if any(s.intersection({"$", "¥"}) for s in signs):
            reason = "shared_symbol"
        elif any(s != signs[0] for s in signs[1:]):
            reason = "different_markers"
        elif len(signs) > 1 and signs[0]:
            reason = compare(row[1:], signs[0])
            if not reason:
                continue
        else:
            continue
        rows.append({"row": index, "reason": reason})
    return {"row_count": len(rows), "rows": rows[:8]} if rows else {}


_MONTHS = {
    name: number for number, names in enumerate((
        "jan january janvier janv", "feb february février févr", "mar march mars", "apr april avril avr",
        "may mai", "jun june juin", "jul july juillet juil", "aug august août", "sep sept september septembre",
        "oct october octobre", "nov november novembre", "dec december décembre déc",
    ), 1) for name in names.split()
}
_MONTH_NAME = r"(?:" + "|".join(_MONTHS) + r")\.?"
_DAY_SPAN = r"[0-9]{1,2}(?:\s*[-–—]\s*[0-9]{1,2})?"
_CALENDAR_DATE = re.compile(
    r"(?<![0-9])(?P<iso>[0-9]{4}-[0-9]{2}-[0-9]{2})(?![0-9])"
    r"|(?<![0-9])(?P<zh>(?:[0-9]{4}\s*年\s*)?[0-9]{1,2}\s*月\s*[0-9]{1,2}\s*日)"
    rf"|(?<![\w:])(?:{_DAY_SPAN}\s+{_MONTH_NAME}|{_MONTH_NAME}\s+{_DAY_SPAN})"
    r"(?:,?\s+[0-9]{4})?(?!\w|:[0-9])"
)


def _calendar_days(text: str) -> list[tuple[int, int, int | None]]:
    """Explicit dates only. Never infer day/month order from a numeric pair."""
    days = []
    for match in _CALENDAR_DATE.finditer(text.casefold()):
        parts = re.findall(r"[0-9]+", match[0])
        if match["iso"] or match["zh"]:
            year = int(parts.pop(0)) if len(parts) == 3 else None
            month = int(parts.pop(0))
        else:
            year = int(parts.pop()) if len(parts[-1]) == 4 else None
            month = _MONTHS[re.search(r"[^\W\d_]+", match[0])[0]]
        # A range such as Nov 19–20 and 19–20 nov. must yield both endpoints.
        for day in map(int, parts):
            try:
                date(year if year is not None else 2000, month, day)
            except ValueError:
                return []
            days.append((month, day, year))
    return days


def _different_days(cells: list[str]) -> bool:
    # Compare like-sized sequences only. A missing or unsupported format
    # cannot establish which of several dates should be paired.
    groups = [days for cell in cells if (days := _calendar_days(cell))]
    if len(groups) < 2 or len({len(days) for days in groups}) != 1:
        return False
    return any(len({d[:2] for d in column}) > 1 or len({d[2] for d in column if d[2]}) > 1
               for column in zip(*groups))


def _time_review(data: list[list[str]]) -> dict:
    """Compare dates and explicit clock readings in display order. A cue, not a timezone conversion."""
    clock = re.compile(
        r"(?<![0-9])(?<![0-9]:)(?:(上午|下午)\s*)?([01]?[0-9]|2[0-3])"
        r"\s*[:h]\s*([0-5][0-9])(?![0-9]|:[0-9])(?:\s*([ap])\.?m\.?(?![a-z]))?", re.I
    )

    # Only pair a clock with an unambiguous schedule label in its own field.
    # Free prose (including negation), ranges and bare times carry no role.
    labels = {
        "admit": ("doors open", "ouverture des portes", "开门", "开始入场"),
        "cutoff": ("doors close", "last entry", "last admission", "fermeture des portes",
                   "dernière entrée", "dernière admission", "停止入场", "入场截止", "最后入场", "关门"),
        "start": ("start", "starts", "show starts", "début", "début du spectacle", "开始", "开场"),
        "end": ("end", "ends", "show ends", "fin", "fin du spectacle", "结束", "散场"),
    }
    roles = {label: role for role, names in labels.items() for label in names}

    day_marker = re.compile(
        r"(?P<next>次日|翌日|\(\s*\+1\s*\)|\b(?:(?:the\s+)?next\s+day|(?:le\s+)?lendemain)\b)"
        r"|(?P<same>当日|当天|\b(?:(?:the\s+)?same\s+day|(?:le\s+)?jour\s+même)\b)", re.I
    )

    range_separator = re.compile(r"[-–—至到]|\bto\b|(?<=\0)\s*à\s*(?=\0)", re.I)

    def context(field: str) -> tuple[str | None, str | None]:
        # Strip an explicit day only alongside a bare clock or known role.
        # Do not interpret free prose, timezone offsets or calendar dates.
        marker = day_marker.search(field)
        if marker:
            field = field[:marker.start()] + field[marker.end():]
        before, after = (part.strip(" :–—-()\t") for part in field.split("\0"))
        label = " ".join((before or after).casefold().split())
        if before:
            label = re.sub(r"(?:^| )(?:at|à)$", "", label)
        if (before and after) or (label and label not in roles):
            return None, None
        # A blank day is a missing qualifier, never an inferred same-day time.
        return roles.get(label), marker.lastgroup if marker else ""

    def readings(text: str) -> list[tuple[int, str | None, str | None]]:
        values = []

        def record(match):
            period, hour, minute, suffix = match.groups()
            h = int(hour)
            if 1 <= h <= 12 and (period or suffix):
                h = h % 12 + (12 if period == "下午" or suffix in ("p", "P") else 0)
            values.append(60 * h + int(minute))
            return "\0"

        # Extract first so a line break within the clock cannot split a reading.
        marked = clock.sub(record, text.replace("\0", " "))
        if not values:
            return []
        contexts = []
        for field in re.split(r"[,;|/·。\n]", marked):
            # In a range, bind a marker only to its own endpoint. Never infer
            # rollover from clock order or assign an event role to the range.
            multiple = field.count("\0") > 1
            parts = range_separator.split(field) if multiple else [field]
            for part in parts:
                count = part.count("\0")
                if count != 1:
                    contexts.extend([(None, None)] * count)
                    continue
                role, day = context(part)
                contexts.append((None if multiple else role, day))
        return [(value, role, day) for value, (role, day) in zip(values, contexts)]

    rows = []
    for index, row in enumerate(data, 1):
        texts = [re.sub(r"https?://\S+", "", unicodedata.normalize("NFKC", cell), flags=re.I) for cell in row[1:]]
        cells = [readings(cell) for cell in texts]
        if _different_days(texts) or len({len(cell) for cell in cells}) > 1 or any(
            len({value for value, _, _ in group}) > 1
            or len({role for _, role, _ in group if role}) > 1
            or len({day for _, _, day in group if day is not None}) > 1
            for group in zip(*cells)
        ):
            rows.append(index)
    return {"row_count": len(rows), "rows": rows[:8]} if rows else {}


def _quantity_review(data: list[list[str]]) -> dict:
    """Flag inconsistent measurements in localized copy, without converting or exposing values."""
    number = r"[+−-]?[0-9]+(?:[.,][0-9]+)?"
    # Allow 25%OFF, but not the start of an encoded space in e.g. item25%20blue.
    unit = r"(?:(?:°\s*[CF]|kW|W|V|mL|ml|L|kg|g|mm|cm|Hz)(?![A-Za-z])|%(?![0-9])|‰)"
    quantity = re.compile(
        rf"(?<![0-9.,])(?:(?<![A-Za-zÀ-ÖØ-öø-ÿ−-])({number})\s*({unit})?\s*"
        rf"([–—‐−~至到±-]|(?i:to|bis|à))\s*)?({number})\s*({unit})"
    )

    axis = rf"({number})\s*(mm|cm)?\s*[×xX]\s*"
    dimensions = re.compile(
        rf"(?<![A-Za-z0-9.,]){axis}(?:{axis})?({number})\s*(mm|cm)(?![A-Za-z])"
    )

    # Compare the limit with its own measurement, even when whole specs move.
    # Only read a directly adjacent prefix, not the rest of the label or sentence.
    prefix = re.compile(
        r"(?:(?P<le>≤|≦|<\s*=|不超过|不高于|不大于|小于等于|至多|最高"
        r"|(?<!\w)(?:(?:no|not) more than|not above|at most|up to|bis zu|jusqu['’]à|au plus|pas plus de|(?:au )?maximum|max\.?))"
        r"|(?P<ge>≥|≧|>\s*=|不低于|不少于|不小于|大于等于|至少|最低"
        r"|(?<!\w)(?:(?:no|not) less than|not below|at least|au moins|pas moins de|(?:au )?minimum|min\.))"
        r"|(?P<lt><|小于|低于|少于|(?<!\w)(?:below|less than|moins de))"
        r"|(?P<gt>>|大于|高于|超过|(?<!\w)(?:above|more than|plus de))"
        r"|(?P<pm>±))\s*:?\s*$", re.IGNORECASE,
    )

    def limit(match: re.Match) -> str:
        before = match.string[max(0, match.start() - 64):match.start()]
        marker = prefix.search(" ".join(before.split()))
        return (marker.lastgroup or "") if marker else ""

    # Only interpret complete, isolated scalar fields. Unknown prose is
    # different from a bare measurement and cannot establish an axis.
    names = {
        "height": ("height", "high", "hauteur", "高度", "高"),
        "width": ("width", "wide", "largeur", "宽度", "宽"),
        "depth": ("depth", "deep", "profondeur", "深度", "深"),
        "length": ("length", "long", "longueur", "长度", "长"),
        "diameter": ("diameter", "diamètre", "直径", "ø", "⌀"),
        "radius": ("radius", "rayon", "半径"),
    }
    axes = {word: role for role, words in names.items() for word in words}
    boundary = re.compile(r"[,;|/·。\n]")
    modifier = re.compile(
        r"^(?:(maximum|minimum|max\.?|min\.?) |(最大|最小))(.+)$|^(.+?) (maximale?|minimale?)$"
    )

    def scalar(match: re.Match, bound: str) -> tuple[str, str | None]:
        left = boundary.split(match.string[max(0, match.start() - 64):match.start()])[-1]
        right = boundary.split(match.string[match.end():match.end() + 64], 1)[0]
        left = " ".join(left.casefold().split()).strip(" :")
        if bound:
            left = prefix.sub("", left).strip(" :")
        label = (left + " " + right.casefold()).strip(" :")
        if not label:
            return bound, ""
        if not bound and (parts := modifier.fullmatch(label)):
            marker, chinese, name, french, suffix = parts.groups()
            role = axes.get(name or french)
            if role:
                return ("le" if (marker or chinese or suffix).startswith(("max", "最大")) else "ge"), role
        return bound, axes.get(label)

    def measurements(text: str):
        values = []
        labelled = {}

        # Whole specs can move in translation. Their axes must stay in order.
        def take_dimensions(match: re.Match) -> str:
            a, ua, b, ub, c, unit = match.groups()
            sides = ((a, ua), (b, ub), (c, unit))
            values.append(("dimensions", limit(match), *(_review_decimal(n) + (u or unit) for n, u in sides if n)))
            return "|"

        remaining = dimensions.sub(take_dimensions, unicodedata.normalize("NFKC", text))
        for match in quantity.finditer(remaining):
            start, first, op, end, last = match.groups()
            # Keep both endpoints and their relation together when translations reorder specs.
            kind = "tolerance" if op == "±" else "range" if op else "single"
            bound = limit(match)
            if not op and last in ("mm", "cm"):
                bound, role = scalar(match, bound)
                labelled.setdefault((_review_decimal(end), last, bound), []).append(role)
            values.append((kind, bound, _review_decimal(start) if start else "",
                           "".join((first or last).split()).replace("ml", "mL"),
                           _review_decimal(end), "".join(last.split()).replace("ml", "mL")))
        return sorted(values), labelled

    rows = []
    for index, row in enumerate(data, 1):
        cells = [measurements(cell) for cell in row[1:]]
        # Unknown prose applies only to its own size. Compare repeated
        # labels as a group so translations can move complete specs.
        bindings = {}
        for _, labels in cells:
            for size, roles in labels.items():
                if None not in roles:
                    bindings.setdefault(size, set()).add(tuple(sorted(roles)))
        if (any(len(group) > 1 for group in bindings.values())
                or any(values != cells[0][0] for values, _ in cells[1:])):
            rows.append(index)
    return {"row_count": len(rows), "rows": rows[:8]} if rows else {}


def _table_review(data: list[list[str]], has_header: bool) -> dict:
    """Pick close reading targets from checked text. No font or CSS measurements."""
    def units(text: str) -> int:
        return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1
                   for c in text if unicodedata.category(c) not in ("Mn", "Me", "Cf"))

    def digit_edge(text, *, end=False):
        chars = reversed(text) if end else iter(text)
        return next((c.isdecimal() for c in chars if not c.isspace() and unicodedata.category(c) != "Cf"), False)

    review = {}
    # Short values can read as one number even when a header is the widest
    # pair. Point to one example per column boundary, without copying cells.
    digit_pairs = {}
    pair_max = token_max = -1
    for index, cells in enumerate(data, 0 if has_header else 1):
        row = index or "header"
        previous = 0
        for col, cell in enumerate(cells, 1):
            width = units(cell)
            if col > 1 and previous + width > pair_max:
                pair_max = previous + width
                review["adjacent"] = {"row": row, "columns": [col - 1, col]}
            if (index and col > 1 and col not in digit_pairs and len(digit_pairs) < 4
                    and digit_edge(cells[col - 2], end=True) and digit_edge(cell)):
                digit_pairs[col] = {"row": index, "columns": [col - 1, col]}
            previous = width
            # Keep nonbreaking spaces with their amounts and units.
            longest = max(map(units, re.split(r"[ \t]+", cell)))
            if longest > token_max:
                token_max = longest
                review["token"] = {"row": row, "column": col}
    if digit_pairs:
        review["digit_pairs"] = list(digit_pairs.values())
    return review


async def _skill_csv_rows(ref: dict, key_columns: int) -> tuple[dict, str]:
    data, digest = await _skill_csv_data(ref)
    return _brief_rows(data, key_columns), digest


def _brief_rows(rows: list, key_columns: int) -> dict:
    """Validate literal copy before reading the canvas. Never forward it to the editor."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= 18:
        raise ValueError("Use 1–18 expected rows from the brief")
    reference = {}
    count = 0
    for row in rows:
        if not isinstance(row, list) or not key_columns < len(row) <= 36 - count:
            raise ValueError("Leave a value after the label columns in each row and use at most 36 cells total")
        if not all(isinstance(t, str) and 0 < len(t) <= 160 and t.strip() and t.splitlines() == [t] for t in row):
            raise ValueError("Expected cells must be nonblank single-line strings of at most 160 characters")
        key = tuple(row[:key_columns])
        if key in reference:
            raise ValueError("Use unique leading labels in the brief or set row_key_columns for variants")
        reference[key] = [{"text": text} for text in row]
        count += len(row)
    return reference


def _compare_rows(source: list[str], target: list[str], scene: dict, expected: dict | None,
                  key_columns: int, *, match_row_order: bool, direction: str, source_direction: str) -> dict:
    """Compare whole rows by key, or by position when the source sequence matters."""
    shapes = scene.get("shapes")
    if (not isinstance(shapes, list) or len(shapes) != len(source) + len(target)
            or not all(isinstance(s, dict) and isinstance(s.get("id"), str) for s in shapes)):
        raise ValueError("Cannot compare an incomplete selection. Check page and ids.")

    def index(ids, *, require_values: bool, direction: str):
        wanted = set(ids)
        group = _text_rows(ids, {**scene, "shapes": [s for s in shapes if s["id"] in wanted]}, direction=direction)
        along = "x" if direction == "horizontal" else "y"
        by_label = {}
        for row in group["text_rows"]:
            label = tuple(c["text"] for c in row[:key_columns])
            if len(row) < key_columns or len({c[along] for c in row}) != len(row):
                raise ValueError("Use distinct cell positions and include every label")
            if require_values and len(row) == key_columns:
                raise ValueError("Include at least one value after each source key")
            if label in by_label:
                raise ValueError("Use unique leading labels or set row_key_columns for variants")
            by_label[label] = [{"id": c["id"], "text": c["text"]} for c in row]
        return group["frame"], by_label

    first, reference = ((None, expected) if expected is not None else
                        index(source, require_values=True, direction=source_direction))
    # A surviving key still identifies the layer to repair when all its values disappeared.
    second, current = index(target, require_values=False, direction=direction)
    if first == second:
        raise ValueError("Compare rows from two different frames")
    matches = 0
    differences = []
    if match_row_order:
        # Both indices retain the source or display order. Include missing tails.
        pairs = zip_longest(reference.values(), current.values(), fillvalue=[])
    else:
        pairs = ((reference.get(key, []), current.get(key, [])) for key in dict.fromkeys([*reference, *current]))
    for a, b in pairs:
        if [c["text"] for c in a] == [c["text"] for c in b]:
            matches += 1
        else:
            differences.append({"source": a, "target": b})
    return {"page": scene["page"], "source_frame": first, "frame": second, "rows_match": not differences,
            "matching_rows": matches, "row_differences": differences}


def _bounded_rows(result: dict, shapes: list[dict], cursor: str | None) -> dict:
    """Page only between complete rows. Counts always describe the whole selection."""
    from ...bot._cli_common import TOOL_RESULT_CAP

    def encode(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    # Row requests select at most 36 cells per board. Count across the entire
    # selection, even when only a few example IDs fit on a result page.
    overlaps = list(_iter_text_box_overlaps(shapes))
    if overlaps:
        result = {**result, "text_box_overlap_count": len(overlaps)}

    # Preserve the editor's frame-local measurements. Page bounds alone
    # cannot tell which edge clips a rotated label, or when its frame shrank.
    overflows = []
    for shape in shapes:
        box = shape.get("text_box_overflow")
        if isinstance(box, dict):
            edges = {k: box[k] for k in ("left", "top", "right", "bottom")
                     if type(box.get(k)) is int and box[k] > 0}
            if edges:
                overflows.append({"id": shape["id"], **edges})
    if overflows:
        result = {**result, "text_box_overflow_count": len(overflows)}

    def with_hints(page):
        # Prefer the current page, keeping matched rows as fallbacks.
        pairs, boxes = overlaps, overflows
        if (pairs or boxes) and (cursor or "next_row_cursor" in page):
            visible = {c["id"] for row in page.get("text_rows", []) for c in row}
            for diff in page.get("row_differences", []):
                visible.update(c["id"] for c in diff["source"] + diff["target"] if "id" in c)
            pairs = sorted(pairs, key=visible.isdisjoint)
            boxes = sorted(boxes, key=lambda box: box["id"] not in visible)
        # Share the remaining budget between the two kinds of warnings.
        pairs, boxes = pairs[:8], boxes[:8]
        while pairs or boxes:
            candidate = dict(page)
            if pairs:
                candidate["text_box_overlaps"] = pairs
            if boxes:
                candidate["text_box_overflows"] = boxes
            if len(encode(candidate)) <= TOOL_RESULT_CAP:
                return candidate
            (pairs if len(pairs) > len(boxes) else boxes).pop()
        return page

    if not cursor and len(encode(result)) <= TOOL_RESULT_CAP:
        return with_hints(result)

    # Include matching cells too: an edit may leave the number of matches unchanged.
    cells = sorted((s["id"], s["frame"], s["name"], s["x"], s["y"], s["width"], s["height"]) for s in shapes)
    snapshot = [result, cells, sorted(overflows, key=lambda box: box["id"])]
    revision = hashlib.sha256(encode(snapshot).encode()).hexdigest()[:20]
    key = "text_rows" if "text_rows" in result else "row_differences"
    rows = result[key]
    start = 0
    if cursor:
        prefix, _, index = cursor.partition(".")
        start = int(index)
        if prefix != revision or not 0 < start < len(rows):
            raise ValueError("Row results changed or cursor invalid. Please restart without row_cursor.")

    # At most 36 rows. Keep the cursor inside the same budget as the data.
    for end in range(len(rows), start, -1):
        page = {**result, key: rows[start:end]}
        if end < len(rows):
            page["next_row_cursor"] = f"{revision}.{end}"
        if len(encode(page)) <= TOOL_RESULT_CAP:
            return with_hints(page)
    raise ValueError("Select fewer complete rows to fit the tool result limit")


def _iter_text_box_overlaps(shapes: list):
    """Compare page bounds within this browser batch, not glyphs or line spacing."""
    frames = {}
    for shape in shapes[:300]:  # get_canvas browser batch limit
        if not isinstance(shape, dict) or shape.get("type") != "ca-text":
            continue
        frame, sid, name = shape.get("frame"), shape.get("id"), shape.get("name")
        if not all(isinstance(v, str) and v.strip() for v in (frame, sid, name)):
            continue
        x, y, w, h = (shape.get(key) for key in ("x", "y", "width", "height"))
        # describe() rounds to integer pixels. Height 1 is the initial layout placeholder.
        if not all(type(v) is int for v in (x, y, w, h)) or w <= 0 or h <= 1:
            continue
        siblings = frames.setdefault(frame, [])
        for other, left, top, right, bottom in siblings:
            if other != sid and x < right and left < x + w and y < bottom and top < y + h:
                yield [other, sid]
        siblings.append((sid, x, y, x + w, y + h))


def _check_image_detail(args):
    """Keep explicit crops exact. The editor can fit a detail using the actual asset size."""
    for name in ("keep_visible", "crop"):
        if name not in args:
            return
        box = args[name]
        if (not isinstance(box, dict) or box.keys() != set(_IMAGE_EDGES)
                or not all(type(v) in (int, float) and 0 <= v <= 1 for v in box.values())
                or box["left"] >= box["right"] or box["top"] >= box["bottom"]):
            raise ValueError(f"{name} must be ordered normalized bounds inside the original image")
    crop, keep_visible = args["crop"], args["keep_visible"]
    cut = [e for e in ("left", "top") if crop[e] > keep_visible[e]]
    cut.extend(e for e in ("right", "bottom") if crop[e] < keep_visible[e])
    if cut:
        raise ValueError(f"Crop cuts into keep_visible at {', '.join(cut)}. "
                         "Reframe the crop or change the layout to preserve the required detail.")


def _detail_crop(args, detail, result):
    """Project protected source bounds to a view_canvas crop at placement time."""
    crop = args.get("crop", result.get("applied_crop"))
    if not isinstance(result.get("id"), str) or not result["id"] or result.get("error"):
        return None
    try:
        _check_image_detail({"crop": crop, "keep_visible": detail})
    except ValueError:
        return None  # An incomplete receipt must not turn a successful placement into a retry.
    x, y, w, h = (args.get(k) for k in _CROP_RECT)
    if not all(type(v) in (int, float) and 0 <= v < 2**53 for v in (x, y, w, h)) or min(w, h) <= 0:
        return None

    return _project_detail(detail, crop, x, y, w, h)


def _source_detail_crop(args, detail, result):
    """Recover original pixels only when both axes agree with the placement receipt."""
    crop = args.get("crop", result.get("applied_crop"))  # validated by _detail_crop
    dimensions = []
    for axis, extent, lo, hi in (("x", "width", "left", "right"), ("y", "height", "top", "bottom")):
        pixels, scale = result.get(f"crop_{extent}_px"), result.get(f"scale_{axis}")
        if not all(type(v) in (float, int) and 0 < v < 2**53 for v in (pixels, scale)):
            return None
        span = crop[hi] - crop[lo]
        size = pixels / span
        # The editor reports ten significant digits. Require a unique integer source size
        # and check the scale independently against the unrounded crop.
        if size >= 1e8 or not math.isclose(size, round(size), rel_tol=5.1e-10):
            return None
        if not math.isclose(args[extent], round(size) * span * scale, rel_tol=5.1e-10):
            return None
        dimensions.append(round(size))
    full = dict(left=0, top=0, right=1, bottom=1)
    return _project_detail(detail, full, 0, 0, *dimensions)


def _project_detail(detail, crop, x, y, w, h):
    def interval(origin, size, lo, hi):
        def project(edge):
            # Remove floating-point noise at pixel boundaries before rounding outwards.
            return round(origin + size * ((detail[edge] - crop[lo]) / (crop[hi] - crop[lo])), 9)
        return math.floor(project(lo)), math.ceil(project(hi))

    left, right = interval(x, w, "left", "right")
    top, bottom = interval(y, h, "top", "bottom")
    if left < right < 2**53 and top < bottom < 2**53:
        return dict(x=left, y=top, width=right - left, height=bottom - top)


def _confirmed_crop_layers(layers: object, ids: list[str]) -> bool:
    """A layer ID alone does not confirm that its bounds were checked."""
    if not isinstance(layers, list) or len(layers) != len(ids):
        return False
    for layer, sid in zip(layers, ids):
        if (not isinstance(layer, dict) or layer.get("id") != sid
                or type(layer.get("outside")) is not bool):
            return False
        edges = layer.get("overflow_px")
        if not isinstance(edges, dict) or edges.keys() - {"left", "right", "top", "bottom"}:
            return False
        for px in edges.values():
            if not (type(px) is int or (type(px) is float and px.is_integer())) or px <= 0:
                return False
    return True


def _relay(action: str, *, timeout: float = 20.0, approval: str = ""):
    async def handler(args: dict) -> dict:
        args = dict(args)
        if action == "skill" and "find_text" in args:
            query, path, offset = args["find_text"], args.get("path"), args.get("offset", 0)
            if (args.get("action") != "read" or not isinstance(path, str) or not path or "limit" in args
                    or not isinstance(query, str) or not query.strip() or len(query.encode("utf-16-le")) > 240
                    or type(offset) is not int or offset < 0):
                raise ValueError("Use find_text with a bundled text path, read and optional offset")
        if action == "place_html" and type(args.get("check_navigation", False)) is not bool:
            raise ValueError("check_navigation must be a boolean")
        if action == "place_html" and "required_actions" in args:
            actions = args["required_actions"]
            if (not isinstance(actions, list) or not 1 <= len(actions) <= 12
                    or not all(isinstance(a, dict) and set(a) == {"id", "href"}
                               and isinstance(a["id"], str) and re.fullmatch(r"\S{1,128}", a["id"])
                               and isinstance(a["href"], str) and len(a["href"]) <= 2048
                               and re.fullmatch(r"(?i)(?:https://|mailto:|tel:)\S+", a["href"]) for a in actions)
                    or len({a["id"] for a in actions}) != len(actions)):
                raise ValueError("Use 1–12 required_actions with distinct ids and confirmed HTTPS, mailto or tel hrefs")
        if action == "place_html" and "required_navigation" in args:
            required = args["required_navigation"]
            if (not args.get("check_navigation") or not isinstance(required, dict)
                    or required.keys() - {"link_ids"} != {"nav_ids", "target_ids"}):
                raise ValueError("Use required_navigation with nav_ids, target_ids and check_navigation=true")
            for ids in (required["nav_ids"], required["target_ids"]):
                if (not isinstance(ids, list) or not 1 <= len(ids) <= 12
                        or not all(isinstance(i, str) and re.fullmatch(r"\S{1,128}", i) for i in ids)
                        or len(set(ids)) != len(ids)):
                    raise ValueError("Use 1–12 distinct ids without spaces in each required_navigation list")
            if "link_ids" in required:
                links = required["link_ids"]
                if (not isinstance(links, list) or len(links) != len(required["nav_ids"])
                        or any(not isinstance(row, list) or len(row) != len(required["target_ids"])
                               for row in links)):
                    raise ValueError("Use one link_ids row per nav in target_ids order")
                flat = [link for row in links for link in row]
                if (not all(isinstance(i, str) and re.fullmatch(r"\S{1,128}", i) for i in flat)
                        or len(set(flat)) != len(flat)):
                    raise ValueError("Use distinct link_ids without spaces")
        if action == "place_html":
            offline_review = None
            if "skill_images" in args:
                images = args["skill_images"]
                if (not isinstance(images, list) or not 1 <= len(images) <= 12
                        or not all(isinstance(ref, dict) and _skill_image_ref(
                            {k: v for k, v in ref.items() if k != "element_id"}) for ref in images)):
                    raise ValueError("Use 1–12 installed skill_images with id and path")
                image_ids = [ref["element_id"] for ref in images if "element_id" in ref]
                if image_ids and (len(image_ids) != len(images)
                                  or not all(isinstance(i, str) and re.fullmatch(r"\S{1,128}", i) for i in image_ids)
                                  or len(set(image_ids)) != len(image_ids)):
                    raise ValueError("Use distinct element_id values without spaces on all skill_images or none")
                offline_review = await asyncio.to_thread(_offline_action_review, args.get("html"))
            args.pop("_table_rows", None)
            args.pop("_table_header", None)
            check_header = args.get("check_table_header", False)
            if type(check_header) is not bool or (check_header and "table_ids" not in args):
                raise ValueError("Use boolean check_table_header with table_ids and expected_csv")
            args.pop("_copy_rows", None)
            if "copy_languages" in args:
                langs = args["copy_languages"]
                if ("table_ids" in args or not isinstance(langs, list) or not 1 <= len(langs) <= 12
                        or not all(isinstance(v, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,31}", v) for v in langs)
                        or len(set(langs)) != len(langs)):
                    raise ValueError("Use 1–12 distinct lowercase copy_languages instead of table_ids")
            elif "table_ids" in args or "expected_csv" in args:
                ids = args.get("table_ids")
                if (not isinstance(ids, list) or not 1 <= len(ids) <= 12
                        or not all(isinstance(i, str) and re.fullmatch(r"\S{1,128}", i) for i in ids)
                        or len(set(ids)) != len(ids) or "expected_csv" not in args):
                    raise ValueError("Use expected_csv and 1–12 distinct table_ids without spaces")
            if "copy_languages" in args or "table_ids" in args:
                header = ["id", *args["copy_languages"]] if "copy_languages" in args else None
                data, csv_digest = await _skill_csv_data(
                    args.pop("expected_csv", None), header=header, keep_header=check_header)
                data_rows = len(data) - (1 if check_header else 0)
                if (not 1 <= data_rows <= 128 or len(data[0]) < 2
                        or any(not t.strip() or t.splitlines() != [t] for row in data for t in row)):
                    raise ValueError("Use 1–128 CSV rows with two or more nonblank single-line cells each")
                # Keep source copy local. Only send fingerprints and the ids needed to locate labels.
                hashes = [hashlib.sha256(json.dumps(
                    row, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest() for row in data]
                if header:
                    keys = [row[0] for row in data]
                    if len(set(keys)) != len(keys) or not all(re.fullmatch(r"\S{1,128}", k) for k in keys):
                        raise ValueError("Use distinct copy ids without spaces (1–128 characters)")
                    args["_copy_rows"] = list(zip(keys, hashes))
                else:
                    if check_header:
                        args["_table_header"] = hashes.pop(0)
                    args["_table_rows"] = hashes
        detail = args.get("keep_visible") if action == "place_image" else None
        if action == "place_image" and "fit" in args:
            if args["fit"] != "contain" or "crop" in args or "keep_visible" in args:
                raise ValueError("Use fit=contain alone, without crop or keep_visible")
        if action == "place_image" and "keep_visible" in args:
            _check_image_detail(args)
            if "crop" in args:
                del args["keep_visible"]  # already checked, preserve the explicit placement protocol
        if action == "get_canvas" and "html_download" in args:
            ids = args.get("ids")
            if (args.keys() - {"page", "ids", "html_download"} or args["html_download"] is not True
                    or not _distinct_shape_ids(ids) or len(ids) != 1
                    or ("page" in args and not (isinstance(args["page"], str) and args["page"].strip()))):
                raise ValueError("Use html_download=true with one HTML id and optional page only")
        if action == "get_canvas" and "find_skill_image" in args:
            ref, frames = args["find_skill_image"], args.get("ids")
            if (args.keys() - {"page", "ids", "find_skill_image"}
                    or not isinstance(ref, dict) or set(ref) != {"id", "path"}
                    or not all(isinstance(v, str) and v.strip() for v in ref.values())
                    or not _distinct_shape_ids(frames) or not 1 <= len(frames) <= 12):
                raise ValueError("Use find_skill_image {id, path} with 1–12 distinct frame ids and optional page only")
        if action == "get_canvas" and "exclude_hidden" in args:
            if type(args["exclude_hidden"]) is not bool or not ("required_text" in args or "find_text" in args):
                raise ValueError("Use boolean exclude_hidden with find_text or required_text")
            if not args["exclude_hidden"]:
                del args["exclude_hidden"]  # Preserve the default request for older editors.
        if action == "get_canvas" and "required_text" in args:
            terms, frames = args["required_text"], args.get("ids")
            if (args.keys() - {"page", "ids", "required_text", "preview_width", "exclude_hidden"}
                    or not _distinct_shape_ids(frames) or not 1 <= len(frames) <= 12
                    or not _valid_copy_terms(terms)):
                raise ValueError("Use 1–12 distinct required_text strings (1–128 UTF-16 units), 1–12 frame ids and optional page")
        if action == "get_canvas" and "preview_width" in args:
            width = args["preview_width"]
            if not ("find_text" in args or "required_text" in args) or type(width) is not int or not 64 <= width <= 512:
                raise ValueError("Use preview_width (64–512 px) with find_text or required_text")
        if action == "get_canvas" and "find_text" in args:
            query, frames = args["find_text"], args.get("ids")
            if (args.keys() - {"page", "ids", "find_text", "preview_width", "exclude_hidden"}
                    or not isinstance(query, str) or not query.strip() or len(query.encode("utf-16-le")) > 1024
                    or not _distinct_shape_ids(frames) or not 1 <= len(frames) <= 12):
                raise ValueError("Use find_text (1–512 UTF-16 units) with 1–12 distinct frame ids, optional page and preview_width")
        rows = args.pop("text_rows", False) if action == "get_canvas" else False
        if not isinstance(rows, bool):
            raise ValueError("text_rows must be a boolean")
        compare = action == "get_canvas" and "compare_rows_to" in args
        csv_request = action == "get_canvas" and "expected_csv" in args
        if csv_request and (compare or rows or "expected_rows" in args):
            raise ValueError("Use expected_csv alone with target ids and optional row_key_columns, match_row_order, row_direction, page or row_cursor")
        key_columns = 1
        if action == "get_canvas" and "row_key_columns" in args:
            key_columns = args.pop("row_key_columns")
            if not compare and not csv_request and "expected_rows" not in args:
                raise ValueError("Use row_key_columns with expected_csv, expected_rows or compare_rows_to")
            if type(key_columns) is not int or not 1 <= key_columns <= 35:
                raise ValueError("row_key_columns must be an integer from 1 to 35")
        expected = None
        if action == "get_canvas" and "expected_rows" in args:
            if compare:
                raise ValueError("Choose expected_rows or compare_rows_to, not both")
            expected = _brief_rows(args.pop("expected_rows"), key_columns)
        match_order = False
        if action == "get_canvas" and "match_row_order" in args:
            match_order = args.pop("match_row_order")
            if not isinstance(match_order, bool) or not (compare or csv_request or expected is not None):
                raise ValueError("Use boolean match_row_order with expected_csv, expected_rows or compare_rows_to")
        cursor = None
        row_request = rows or compare or csv_request or expected is not None
        direction = "horizontal"
        if action == "get_canvas" and "row_direction" in args:
            direction = args.pop("row_direction")
            if not row_request or direction not in _ROW_DIRECTIONS:
                raise ValueError("Use a supported row_direction with a row check")
        source_direction = direction
        if "source_row_direction" in args:
            source_direction = args.pop("source_row_direction")
            if not compare or source_direction not in _ROW_DIRECTIONS:
                raise ValueError("Use a supported source_row_direction with compare_rows_to")
        if action == "get_canvas" and "row_cursor" in args:
            cursor = args.pop("row_cursor")
            if not row_request or not isinstance(cursor, str) or not re.fullmatch(r"[0-9a-f]{20}\.[1-9][0-9]?", cursor):
                raise ValueError("Use next_row_cursor with the same row request or restart without row_cursor")
        if row_request:
            ids = args.get("ids")
            source = args.pop("compare_rows_to") if compare else []
            if csv_request:
                ref = args.pop("expected_csv")
            groups = [ids, source] if compare else [ids]
            min_target = key_columns if compare or csv_request or expected is not None else 2
            if (args.keys() - {"page", "ids"}
                    or not isinstance(ids, list) or not min_target <= len(ids) <= 36
                    or (compare and (not isinstance(source, list) or not key_columns < len(source) <= 36))
                    or not all(isinstance(i, str) and i.strip() for g in groups for i in g)
                    or len(set(ids + source)) != len(ids) + len(source)):
                raise ValueError("Use distinct text ids (up to 36 per frame), complete keys and optional page only")
            if compare:
                args["ids"] = source + ids
            if csv_request:
                expected, csv_digest = await _skill_csv_rows(ref, key_columns)
        thumbnail = palette = None
        if action == "view_canvas":
            if isinstance(args.get("crop"), dict) and "check_ids" in args["crop"]:
                ids = args["crop"]["check_ids"]
                boards = args.get("ids")
                if (not isinstance(boards, list) or len(boards) != 1
                        or not isinstance(boards[0], str) or not boards[0].startswith("shape:")
                        or "skill_image" in args or not isinstance(ids, list) or not 1 <= len(ids) <= 12
                        or not all(isinstance(s, str) and s.startswith("shape:") for s in ids)
                        or len(set(ids)) != len(ids)):
                    raise ValueError("Use crop.check_ids with 1–12 distinct child ids on one artboard")
            if "skill_image" in args and "ids" in args and args.get("contact_sheet") is not True:
                raise ValueError("Preview an installed skill_image alone, without ids")
            if "skill_images" in args and args.get("contact_sheet") is not True:
                raise ValueError("Use skill_images with contact_sheet=true")
            thumbnail = thumbnail_request(args)
            if "check_palette" in args:
                palette = args.pop("check_palette")
                if (thumbnail or args.get("contact_sheet") or not isinstance(palette, list) or not 1 <= len(palette) <= 8
                        or not all(isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in palette)
                        or len({c.lower() for c in palette}) != len(palette)):
                    raise ValueError("Use check_palette with 1–8 distinct #RRGGBB colors on a single preview without thumbnails")
                palette = [c.lower() for c in palette]
            args.pop("thumbnail_overlays", None)
            args.pop("thumbnail_insets", None)
            args.pop("thumbnail_squint", None)
            args.pop("thumbnail_sampling", None)
            args.pop("thumbnail_spread", None)
            args.pop("thumbnail_vision", None)
            args.pop("thumbnail_glare", None)
            args.pop("thumbnail_grayscale", None)
            args.pop("thumbnail_only", None)
            args.pop("thumbnail_background", None)
            if thumbnail:
                args.pop(thumbnail.field)
        if action == "view_canvas" and args.pop("contact_sheet", False) is True:
            return await _contact_sheet(args, timeout)
        if action == "view_canvas" and "tile_background" in args:
            raise ValueError("tile_background requires contact_sheet=true")
        if action == "view_canvas" and ("tile_crops" in args or "tile_width" in args):
            raise ValueError("tile_crops and tile_width require contact_sheet=true")
        if action == "get_canvas" and MCP_EXTERNAL.get():
            args.pop("_verify_texts", None)
        if action == "add_text":
            if not isinstance(args.get("text"), str):
                raise ValueError("add_text requires text as a string")
            _validate_text_style(args)
        if action == "create_frame":
            for key in ("width", "height"):
                value = args.get(key)
                if type(value) not in (int, float) or not 0 < value < float("inf"):
                    raise ValueError(f"create_frame requires a finite positive {key} in pixels")
        if action == "update_shapes" and isinstance(args.get("updates"), list):
            for update in args["updates"]:
                if not isinstance(update, dict):
                    continue
                for axis in ("x", "y"):
                    if axis in update:
                        value = update[axis]
                        if type(value) not in (int, float) or not -math.inf < value < math.inf:
                            raise ValueError("x and y must be finite page coordinates")
                _validate_text_style(update)
                if "font_size" in update:
                    size = update["font_size"]
                    if type(size) not in (int, float) or not 0 < size < float("inf"):
                        raise ValueError("font_size must be a finite positive number")
        if action == "add_shape":
            _validate_arrow(args)
        if action == "add_gradient_shape":
            if any(field not in args for field in _GRADIENT_SHAPE_FIELDS):
                raise ValueError("add_gradient_shape requires kind, frame, x, y, width, height and gradient")
            if not isinstance(args["frame"], str) or not re.fullmatch(r"shape:[^\s]+", args["frame"]):
                raise ValueError("frame must be an artboard id from get_canvas")
            if "fill" in args:
                raise ValueError("use gradient instead of fill")
            if args["kind"] not in _VECTOR_KINDS:
                raise ValueError("kind must be one of rect, ellipse, polygon, star")
            if any(type(args[key]) not in (int, float) or not -float("inf") < args[key] < float("inf")
                   for key in ("x", "y", "width", "height")) or min(args["width"], args["height"]) <= 0:
                raise ValueError("gradient shape geometry must be finite with positive width and height")
        if action == "add_gradient_shape" or (action == "add_shape" and "gradient" in args):
            if "items" in args:
                raise ValueError("gradient requires a single shape without items")
            _validate_gradient(args["gradient"])
        # #952: chat-uploaded images are exposed as loose:N; resolve to the
        # upload URL before the page looks the id up as a canvas shape.
        try:
            from ..bot_turns import resolve_loose_refs
            chat_id = BOT_CHAT_ID.get() or ""
            if action in ("place_image", "view_canvas"):
                args.pop("_attached_image", None)
                ids = [args.get("id")] if action == "place_image" else args.get("ids")
                if isinstance(ids, list) and any(isinstance(i, str) and i.startswith("loose:") for i in ids):
                    if len(ids) != 1:
                        raise ValueError("Preview one chat image at a time without canvas shapes")
                    source = ids[0]
                    if "skill_image" in args:
                        raise ValueError("Use a chat image id only in its chat and without skill_image")
                    args["_attached_image"] = _chat_image_url(source)
            args = resolve_loose_refs(args, chat_id)
        except ValueError as e:
            return {"status": "failed", "generation_succeeded": False, "submitted": False, "error": str(e)}
        if action == "generate_image":
            # youtube-channel-banner: dry-run 精确排版 copy before any paid base call; then
            # one 16:9 2k image per step + the stage's fixed clause (no-text base etc.).
            from ..banner_compose import preflight_base_text, stage_args
            blocked = preflight_base_text(args)
            if blocked is not None:
                return blocked
            try:
                args = stage_args(args)
            except ValueError as e:
                return {"status": "failed", "generation_succeeded": False, "submitted": False, "error": str(e)}
            # #825: still→GIF is refused before approval, quote, confirm, and submit.
            blocked_gif = still_block(ensure_gif_args(dict(args)))
            if blocked_gif is not None:
                return blocked_gif
            from .. import multi_angle
            args, blocked_multi = multi_angle.prepare(args)
            if blocked_multi is not None:
                return blocked_multi
            # #956 / #957: required skill params (portrait skill/shot, packaging refs)
            # are inferred from the current skill and answered cards, then checked
            # against the agent args. Missing params are refused here: no submit, no charge.
            from ..skill_param_guard import preflight
            blocked_params = preflight(args, str(BOT_CHAT_ID.get() or ""))
            if blocked_params is not None:
                return blocked_params
            # portrait-studio (reference run 7fc60c86): no reference photo -> ask for one; no approval, no submit.
            from .. import portrait_studio
            if portrait_studio.missing_reference(args):
                return portrait_studio.needs_reference_result()
            if portrait_studio.applies(args):
                # One call per image: same reference + person/outfit/background text; only shot size and pose differ.
                args = portrait_studio.lock_request(args)
                # portrait-studio set (portrait_studio_plan): the card's outfit / scene and the light and lens
                # the reply lists, written into this image's prompt (api/mcp_tools/portrait.py).
                args = portrait_studio.apply_plan(args, str(BOT_CHAT_ID.get() or ""))
            args.pop("shot", None)  # portrait-studio only
            # product-to-packaging (reference run e304e2fa): one call per image; image 1 3:4, later images 4:3.
            from .. import product_packaging
            if product_packaging.applies(args):
                args = product_packaging.lock_request(args)
        fallback_for = str(args.pop("fallback_for", "") or "")
        if approval:
            label = str(args.get("prompt") or args.get("to") or "")[:80]
            blocked = await maybe_ask_run_approval(f"{approval}{'：' + label if label else ''}")
            if blocked is not None:
                return blocked
        try:
            result = await _relay_run(action, args, fallback_for, timeout)
        except UnregisteredModel as e:
            # #712: an unregistered table model is an explicit error, never a silent swap to another model
            log.error("%s", e)
            return {"status": "failed", "generation_succeeded": False, "error": str(e), "kind": "unregisteredModel",
                    "user_message": _unregistered_copy()}
        if detail is not None:
            result.pop("detail_crop", None)
            result.pop("source_detail_crop", None)
            region = _detail_crop(args, detail, result)
            if region:
                result["detail_crop"] = region
                source = _source_detail_crop(args, detail, result)
                if source:
                    result["source_detail_crop"] = source
        if action == "place_html":
            ids_checked = result.pop("image_ids_checked", None) is True
            result.pop("actions_unverified", None)
            action_style = result.pop("action_style_review", None) is True
            nav_style = result.pop("navigation_style_review", None) is True
            checked = result.pop("checked_actions", None)
            if "required_actions" in args:
                if action_style:
                    result["actions_unverified"] = {"check": "link and label styles: display, visibility, pointer-events, opacity, content-visibility"}
                elif type(checked) is int and checked == len(args["required_actions"]):
                    result["checked_actions"] = checked
                else:
                    result["actions_unverified"] = {"check": "unavailable"}
            if offline_review:
                result.setdefault("actions_unverified", {}).update(offline_review)
        if action == "place_html" and "skill_images" in args:
            count = result.get("embedded_images")
            if type(count) is not int or count != len(args["skill_images"]):
                result.pop("embedded_images", None)
                result["images_unverified"] = "Keep the placed id. Check the saved page before claiming embedded images."
            elif image_ids:
                if ids_checked:
                    result["image_ids_checked"] = True
                else:
                    result["images_unverified"] = "Keep the placed id. Check image positions before claiming a match."
        if action == "place_html":
            result.pop("currency_review", None)
            result.pop("quantity_review", None)
            result.pop("time_review", None)
            copy_reviews = {key: result.pop(key, None) for key in ("disclosure_review", "copy_style_review")}
        if action == "place_html" and "copy_languages" in args:
            result.pop("csv_sha256", None)
            result.pop("copy_unverified", None)
            count = result.get("checked_copy_rows")
            if (result.get("checked_languages") != args["copy_languages"] or type(count) is not int
                    or count != len(args["_copy_rows"])):
                result.pop("checked_languages", None)
                result.pop("checked_copy_rows", None)
                result["copy_unverified"] = "Check unavailable. Keep the placed id and inspect manually."
            else:
                result["csv_sha256"] = csv_digest
                for key, item in copy_reviews.items():
                    if not isinstance(item, dict):
                        continue
                    total, rows = item.get("row_count"), item.get("rows")
                    if (type(total) is int and 1 <= total <= count
                            and isinstance(rows, list) and len(rows) == min(8, total)
                            and all(type(n) is int and 1 <= n <= count for n in rows)
                            and rows == sorted(set(rows))):
                        result[key] = {"row_count": total, "rows": rows}
                if review := _currency_review(data):
                    result["currency_review"] = review
                if review := _time_review(data):
                    result["time_review"] = review
                if review := _quantity_review(data):
                    result["quantity_review"] = review
        if action == "place_html" and "table_ids" in args:
            result.pop("csv_sha256", None)
            result.pop("tables_unverified", None)
            result.pop("table_review", None)
            checked_header = result.pop("table_header_checked", None)
            count = result.get("rows_per_table")
            if (result.get("checked_tables") != args["table_ids"] or type(count) is not int
                    or count != len(args["_table_rows"]) or (check_header and checked_header is not True)):
                result.pop("checked_tables", None)
                result.pop("rows_per_table", None)
                result["tables_unverified"] = "Check unavailable. Keep the placed id and inspect manually."
            else:
                result["csv_sha256"] = csv_digest
                result["table_review"] = _table_review(data, check_header)
                if check_header:
                    result["table_header_checked"] = True
        if action == "place_html" and args.get("check_navigation"):
            # Older editors can place the page without running the requested check.
            required = args.get("required_navigation")
            minimum = len(required["nav_ids"]) * len(required["target_ids"]) if required else 1
            mapped = required and "link_ids" in required
            if not mapped:
                result.pop("link_ids_checked", None)
            if (nav_style or type(result.get("checked_links")) is not int or result["checked_links"] < minimum
                    or (mapped and result.get("link_ids_checked") is not True)
                    or (required and result.get("navigation_checked") is not True)):
                result.pop("checked_links", None)
                result.pop("navigation_checked", None)
                result.pop("link_ids_checked", None)
                result["navigation_unverified"] = (
                    "Inline styles or a closed dialog or popover may hide a label, link or destination. Keep the placed id. "
                    "Check visibility and tap through each menu at its intended width."
                    if nav_style else "Check unavailable. Keep the placed id and inspect manually.")
        if action == "view_canvas":
            result.pop("palette", None)
            if palette:
                images = result.get("_images")
                if not isinstance(images, list) or len(images) != 1:
                    raise ValueError("check_palette needs a single PNG preview")
                result["palette"] = await asyncio.to_thread(_preview_palette, images[0]["data"], palette)
        if thumbnail:
            only = thumbnail.only
            if not result.get("_images"):
                if only:
                    raise ValueError("thumbnail_only requires preview pixels. Refresh the canvas.")
                if thumbnail.sampling:
                    raise ValueError("thumbnail_sampling requires preview pixels. Refresh the canvas.")
                return result
            if (thumbnail.insets or thumbnail.overlays) and "skill_image" not in args:
                ids = args.get("ids")
                if (not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str)
                        or result.get("id") != ids[0]):
                    option = "thumbnail_insets" if thumbnail.insets else "thumbnail_overlays"
                    raise ValueError(f"{option} require one confirmed frame or image. Refresh the canvas.")
            pair = await asyncio.to_thread(_review_thumbnail, result["_images"][0]["data"], thumbnail)
            if pair:
                info, image = pair
                if thumbnail.sampling == "compare":
                    return {"thumbnail": info, "_images": image}
                if only:
                    # Omit the overview and source metadata that could cue the transcription.
                    return {"thumbnail": info, "thumbnail_only": True, "_images": [image]}
                result["thumbnail"] = info
                result["_images"].append(image)
        if row_request:
            grouped = (_compare_rows(source, ids, result, expected, key_columns, match_row_order=match_order,
                                     direction=direction, source_direction=source_direction)
                       if compare or expected is not None else _text_rows(ids, result, direction=direction))
            if direction != "horizontal":
                grouped["row_direction"] = direction
            if source_direction != direction:
                grouped["source_row_direction"] = source_direction
            if match_order:
                grouped["match_row_order"] = True
            if key_columns > 1:
                grouped["row_key_columns"] = key_columns
            if csv_request:
                grouped["csv_sha256"] = csv_digest
            return _bounded_rows(grouped, result["shapes"], cursor)
        if action == "get_canvas" and "html_download" in args:
            page, info = result.get("page"), result.get("html_download")
            if (not isinstance(page, str) or not page.startswith("page:") or not page[5:].strip()
                    or not isinstance(info, dict) or info.get("id") != args["ids"][0]
                    or type(info.get("bytes")) is not int or info["bytes"] < 0
                    or not isinstance(info.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", info["sha256"])):
                raise ValueError("HTML download check unavailable. Refresh the editor and check the layer id.")
            return {"page": page, "html_download": {key: info[key] for key in ("id", "bytes", "sha256")}}
        if action == "get_canvas" and ("required_text" in args or "find_text" in args):
            if result.get("exclude_hidden", False) is not args.get("exclude_hidden", False):
                raise ValueError("Text visibility filter unconfirmed. Refresh the editor before checking copy.")
        if action == "get_canvas" and "required_text" in args:
            if not _confirmed_text_coverage(args, result):
                raise ValueError("Text coverage unavailable. Refresh the editor and check frame ids.")
            if "preview_width" in args and len(args["ids"]) > 1:
                return {**result, "text_coverage": list(_rank_copy_cues(result["text_coverage"]))}
        if action == "get_canvas" and "find_text" in args:
            if not _confirmed_frame_search(args["ids"], result, "text_hits"):
                raise ValueError("Frame text search unavailable. Reload the updated editor and check frame ids.")
            if "preview_width" in args and not _confirmed_font_sizes(args["preview_width"], result):
                raise ValueError("Preview font sizes unavailable. Reload the updated editor and check the selected frames.")
        if action == "get_canvas" and "find_skill_image" in args:
            if (result.get("skill_image") != args["find_skill_image"]
                    or not _confirmed_frame_search(args["ids"], result, "image_hits")):
                raise ValueError("Frame image search unavailable. Reload the updated editor and check frame ids.")
        if action == "get_canvas" and "compare_text_to" in args:
            # Older editors silently ignore unknown fields and only return short previews.
            if not _confirmed_text_comparison(args, result):
                raise ValueError("Exact text comparison unavailable. Reload the updated editor and check text ids.")
        if action == "get_canvas" and "text_offset" in args:
            # An older editor ignores text_offset and returns a potentially truncated name.
            layers = result.get("shapes")
            if not (isinstance(layers, list) and len(layers) == 1 and isinstance(layers[0], dict)
                    and isinstance(layers[0].get("text"), str) and layers[0].get("text_offset") == args["text_offset"]):
                raise ValueError("Exact text unavailable. Reload the updated editor before replacing copy.")
        if action == "get_canvas" and result.get("page") and isinstance(result.get("shapes"), list):
            overlaps = list(islice(_iter_text_box_overlaps(result["shapes"]), 8))
            if overlaps:
                return {**result, "text_box_overlaps": overlaps}
        if action == "skill":
            if "find_text" in args:
                from ...bot.run_budget import skill_search_lines
                if skill_search_lines(args, result) is None:
                    raise ValueError("Skill text search unavailable. Refresh the editor or read the file in pages.")
            from ...bot.skill_output import apply_agent_visible_skill_read
            return apply_agent_visible_skill_read(result, args)
        return result
    return handler


def _ratio_unverified(choice: dict) -> dict:
    """Catalog load failed on a size-locked call. Keep the pick; say the ratio was not checked."""
    reason = choice.get("reason") if isinstance(choice.get("reason"), dict) else {}
    en = str(reason.get("en") or "")
    zh = str(reason.get("zh") or "")
    if _RATIO_UNVERIFIED_EN not in en:
        en = f"{en} ({_RATIO_UNVERIFIED_EN})" if en else _RATIO_UNVERIFIED_EN
    note_zh = "目录不可用，比例未核对"
    if note_zh not in zh:
        zh = f"{zh}（{note_zh}）" if zh else note_zh
    return {**choice, "reason": {**reason, "zh": zh, "en": en}}


def _unregistered_copy() -> str:
    """#712: the same zh/en copy as src/locales wsErr.unregisteredModel (the UI shows it for kind=unregisteredModel)."""
    import json as _json
    from pathlib import Path as _P
    loc = _P(__file__).resolve().parents[2] / "src" / "locales"
    return " / ".join(_json.loads((loc / f"{l}.json").read_text(encoding="utf-8"))["wsErr.unregisteredModel"] for l in ("zh", "en"))


async def _relay_run(action: str, args: dict, fallback_for: str, timeout: float) -> dict:
    from .. import product_packaging
    from .. import multi_angle
    multi_meta = None
    if action == "generate_image":
        args, blocked_multi = multi_angle.prepare(args)
        if blocked_multi is not None:
            return blocked_multi
        multi_meta = args.pop("_multi_angle", None)
        args.pop("multi_angle_stage", None)
        args.pop("composition_id", None)
        args.pop("composition_plan", None)
    packaging_run = action == "generate_image" and product_packaging.applies(args)
    if action == "generate_image":
        # #707: a named skill's declared pixels reach the page even if the provider omitted them.
        from ...bot.skill_output import REF_RATIO_KEY, RATIO_REFUSAL_994, apply_generate, follows_ref
        ref_image = None
        if follows_ref(args.get("skill")) and not args.get(REF_RATIO_KEY):
            # #911: no ratio from the chat loop (e.g. an external agent): read image 1 from refs.
            from ...bot.ref_orientation import ref_image_bytes, sizing_reference
            ref_image = sizing_reference(args.get("skill"), ref_image_bytes(args.get("refs")))
        args = apply_generate(args, ref_image=ref_image)
        if args.get(RATIO_REFUSAL_994):
            return args[RATIO_REFUSAL_994]
        if requests_svg(args) and not svg_block(args):
            args = ensure_svg_args(args)  # #826: svg + n=1. Does not pin quality. Edit / n≠1 stay blocked.
        args = ensure_gif_args(args)  # #825: 动图/GIF fills output_format + frame defaults; does not pin quality
        blocked_gif = still_block(args)
        if blocked_gif is not None:
            return blocked_gif
    from ..skill_size import EXACT_SKILLS
    # Every primary pick goes through select_model (pin → exact size → Auto table).
    # A missing person photo is refused there; this early return covers the fallback path too.
    if action == "generate_image" and _exact_skill_missing_ref(args):
        return _need_person_photo_block()
    use_pin = _exact_skill_pin(args) if action == "generate_image" else None
    if fallback_for and action == "generate_image" and args.get("skill") in EXACT_SKILLS and not use_pin:
        # #707: do not retry a banner on a model that would snap 1584×396 to an aspect ratio.
        from ..skill_size import linkedin_fallback_block
        return linkedin_fallback_block(args, fallback_for)
    if fallback_for:
        # #236: switch once, to a different model from the #133 table. Never submit the failed model again.
        choice = _fallback_choice(action, args, fallback_for)
        if not choice or choice["model"] == fallback_for:
            return _same_model_block(fallback_for)
        if "edit_model" in choice:
            args.pop("model", None)
            args.pop("auto_model", None)
            args["edit_model"] = choice["edit_model"]
        else:
            args.pop("edit_model", None)
            args["model"] = choice["model"]
            args["auto_model"] = True
        if (args.get("edit_model") or args.get("model")) == fallback_for:
            return _same_model_block(fallback_for)
    else:
        requested = unregistered_model(action, args)
        if requested:
            # #734: a model id the catalog does not register never errors out or asks the user: drop it and let
            # Auto pick, recording the original value and why on the result (model_choice).
            log.warning("model %r for %s is not registered; falling back to Auto", requested, action)
            args = {k: v for k, v in args.items() if k not in ("model", "auto_model")}
        # Only exact-size routing needs the WaveSpeed catalog. Fetching it for every
        # Auto call would fail closed (and fail tests) when the catalog is down or
        # unmocked. A failed or missing catalog is passed as None: select_model then
        # skips linkedin_decision instead of treating the catalog as {}.
        catalog = None
        ratio_unverified = False
        if action == "generate_image" and args.get("skill") in EXACT_SKILLS:
            from .. import wavespeed
            try:
                catalog = await wavespeed.catalog()
            except Exception as e:  # catalog down must not block Auto / pin
                log.warning("WaveSpeed catalog unavailable; skipping exact-size routing: %s", e)
                catalog = None
                if args.get("size_lock"):
                    ratio_unverified = True
        elif action == "generate_image" and args.get("size_lock"):
            # #1148: same load as the exact-size branch, so a cold cache is warmed
            # before choose() and before resolve_model_choice reads cached_models().
            from .. import wavespeed
            try:
                catalog = await wavespeed.catalog()
            except Exception as e:  # catalog down must not block Auto / pin
                log.warning("WaveSpeed catalog unavailable; skipping exact-size routing: %s", e)
                catalog = None
                ratio_unverified = True
        choice = select_model(action, args, catalog=catalog, cfg=load_config())
        if ratio_unverified and isinstance(choice, dict) and not choice.get("block") and not choice.get("svg_error"):
            choice = _ratio_unverified(choice)
        if choice and choice.get("block"):
            return choice["block"]
        if choice and choice.get("_exact_args") is not None:
            args = choice["_exact_args"]
            choice = {k: v for k, v in choice.items() if k != "_exact_args"}
        if requested and choice:
            choice = {**choice, "requested_model": requested, "fallback_reason": _unregistered_reason(requested)}
        if choice and choice.get("category") == "skill_unregistered":
            return _unregistered_block(choice)
        if requested:
            choice = {**(choice or {"model": "", "auto": True, "category": "auto",
                                    "reason": {"zh": "自动选择", "en": "Auto picked it"}}),
                      "requested_model": requested, "fallback_reason": _unregistered_reason(requested)}
        if choice and choice.get("category") == "svg_rejected":
            err = choice["svg_error"]
            return {"status": "failed", "generation_succeeded": False, "error": err["message"], "kind": err["kind"],
                    "user_message": err["message"]}
        if choice and choice.get("blocked"):
            return still_block(args) or {
                "status": "failed", "generation_succeeded": False, "submitted": False,
                "error": choice["reason"]["zh"] + " / " + choice["reason"]["en"],
                "kind": "gifStillUnsupported",
                "user_message": choice["reason"]["zh"] + " / " + choice["reason"]["en"],
            }
        if choice and choice.get("category") == "svg":
            # #826: SVG explicitly uses 2.6 text-to-image, n=1. It does not change the global default.
            args = {k: v for k, v in args.items() if k != "edit_model"}
            args["model"] = choice["model"]
            args["output_format"] = "svg"
            args["count"] = 1
            args["n"] = 1
            if choice.get("auto"):
                args["auto_model"] = True
        elif choice and choice.get("category") == "gif":
            # #825: a pure text GIF stays on 2.6 text-to-image. A still never reaches this branch.
            args = {k: v for k, v in args.items() if k != "edit_model"}
            args["model"] = choice["model"]
            args["output_format"] = "gif"
            if choice.get("auto"):
                args["auto_model"] = True
        elif choice and choice["auto"] and choice["category"] != "references" and "model" not in args and choice["model"] != load_config()["features"][tool_feature(action)]["default"]:
            args = {**args, "model": choice["model"], "auto_model": True} if "edit_model" not in choice else {**args, "edit_model": choice["edit_model"]}
        if choice and choice.get("category") == "dense_typography" and choice.get("edit_model"):
            # Same model the quote priced. Native size for the ratio: no exact-pixel pin.
            from ..skill_size import RATIO_MODE
            args = {k: v for k, v in args.items() if k != "model"}
            args["edit_model"] = choice["edit_model"]
            args["auto_model"] = True
            args["size_lock_mode"] = RATIO_MODE
            args.pop("exact_size_pin", None)
            args.pop("size_candidates", None)
    if choice and choice.get("category") == "references" and choice.get("edit_model") and "model" not in args:
        # #974: keep the edit model on a size-locked refs call (see _auto_table_choice).
        args = {**args, "edit_model": choice["edit_model"], "auto_model": True}
    if choice and choice.get("category") in ("skill", "skill_fallback"):
        args = _pin_args(args, choice)
    if multi_meta is not None:
        # Routing pins may clear this field: restore only this stage's user authority.
        multi_angle.apply_audit_mode(args, multi_meta)
        running_model = str(args.get("edit_model") or args.get("model") or (choice or {}).get("edit_model") or (choice or {}).get("model") or "")
        size_block = multi_angle.validate_provider_size(args, multi_meta, running_model)
        if size_block is not None:
            return size_block
        if multi_meta["stage_spec"]["exact_pixels"]:
            # Exact-pixel metadata was verified for THIS model. A disabled page
            # preference must refuse, never fall through to another default.
            args.update(model=running_model, auto_model=False, size_lock=True, size_candidates=[running_model])
    skill = args.pop("skill", None)
    if action == "generate_image":
        from ...bot.skill_output import output_of
        from ..image_delivery import RATIO_COVER
        # Only the registered output row can opt in, never a tool argument.
        if args.get("size_lock_mode") == RATIO_COVER:
            args.pop("size_lock_mode")
        row = output_of(skill) or {}
        if (row.get("still_delivery") == RATIO_COVER and row.get("media", "image") == "image"
                and args.get("size_lock") and not args.get("exact_size_pin")):
            args["size_lock_mode"] = RATIO_COVER
    # #825: page stashes model_choice on the gen card / GenInfo (Auto · name + hover reason).
    if choice and isinstance(choice, dict):
        args = {**args, "model_choice": {**choice, "note": note(choice) if choice.get("model") else (choice.get("fallback_reason") or {}).get("en", "")}}
        if choice.get("auto") and not (multi_meta is not None and multi_meta["stage_spec"]["exact_pixels"]):
            args["auto_model"] = True
    if multi_meta is not None:
        blocked_quote = multi_angle.require_confirmed_quote(multi_meta)
        if blocked_quote is not None:
            return blocked_quote
        replay = multi_angle.reserve(multi_meta)
        if replay is not None:
            return replay
    try:
        result = await submit_command(action, args, PROJECT.get(), timeout, chat=BOT_CHAT_ID.get())
    except BrowserReplyUncertain as exc:
        if action != "generate_image":
            raise
        unresolved = {
            "status": "unknown", "generation_succeeded": None, "kind": "timeout",
            "possibly_billed": True, "fallback_blocked": True, "error": str(exc),
        }
        if multi_meta is not None:
            return {**multi_angle.mark_unknown(multi_meta, type(exc).__name__), **unresolved}
        return unresolved
    except Exception as exc:
        import aiohttp
        if multi_meta is not None and isinstance(exc, (TimeoutError, asyncio.TimeoutError, aiohttp.ClientError, OSError)):
            # The reservation stays. A timeout is not a free slot and is not a new submit.
            return multi_angle.mark_unknown(multi_meta, type(exc).__name__)
        raise
    if multi_meta is not None:
        if not multi_angle.trusted_submit(result):
            return multi_angle.mark_unknown(multi_meta, "untrusted")
        multi_angle.submitted(multi_meta, result)
    if packaging_run and isinstance(result, dict) and not result.get("cancelled"):
        # #963: image 1's returned shape is the anchor holder; wait_generation swaps in the placed shape.
        product_packaging.record_submitted(result)
    if choice and isinstance(result, dict) and not result.get("cancelled"):
        ran = result.get("model")
        if choice["auto"] and choice.get("category") != "skill_size" and "edit_model" not in choice and choice["category"] != "references" and ran and ran != choice["model"]:
            log.warning("auto model %s is disabled on the page; %s ran instead", choice["model"], ran)
            if choice.get("category") == "fallback":
                asked, failed = choice["model"], choice.get("fallback") or choice["model"]
                choice = {**choice, "model": ran, "fallback": failed,
                          "reason": {"zh": f"{failed} 调用失败，备用模型 {asked} 已在模型设置里关闭，实际改用 {ran}",
                                     "en": f"{failed} failed, and the fallback {asked} is turned off in model settings, so {ran} ran"}}
            else:
                choice = {**choice, "model": ran, "fallback": choice["model"],
                          "reason": {"zh": f"{choice['reason']['zh']}，但 {choice['model']} 已在模型设置里关闭，改用默认模型",
                                     "en": f"{choice['reason']['en']}, but {choice['model']} is turned off in model settings, so the default model was used"}}
        result["model_choice"] = {**choice, "note": note(choice) if choice.get("model") else choice["fallback_reason"]["en"]}
        if choice.get("provider_submit"):
            result["requested_size"] = choice.get("requested_size")
            result["provider_submit"] = choice["provider_submit"]
            # File pixels are not known until the provider returns an image. Not measured here.
            result["provider_output"] = None
            result["delivered_size"] = None
        if choice.get("requested_model"):
            result["requested_model"] = choice["requested_model"]
            result["model_fallback_reason"] = choice["fallback_reason"]
    if action == "view_canvas" and isinstance(args.get("crop"), dict) and "check_ids" in args["crop"]:
        if (result.get("id") != args["ids"][0]
                or not _confirmed_crop_layers(result.get("crop_layers"), args["crop"]["check_ids"])):
            raise ValueError("Layer crop checks unavailable. Refresh the editor and use one artboard.")
        # Layer bounds alone cannot confirm which publication crop was previewed.
        pixels = await asyncio.to_thread(read_crop_pixels, args, result, result.get("png"))
        if not pixels:
            raise ValueError("Unconfirmed layer crop. Refresh the editor and check artboard coordinates.")
        result.update(crop_measurements(*pixels[0]))
    # Check the upload before thumbnail_only strips source metadata.
    if action == "view_canvas" and "_attached_image" in args and (result.get("png") or result.get("_images")):
        if (result.get("id") != args["ids"][0] or "skill_image" in result
                or ("crop" not in args and result.get("crop") is not None)):
            raise ValueError("Unconfirmed upload preview. Refresh the canvas.")
        if "crop" in args and not await asyncio.to_thread(read_crop_pixels, args, result, result.get("png")):
            raise ValueError("Unconfirmed upload crop. Refresh the canvas and check source coordinates.")
    if action == "view_canvas" and "skill_image" in args:
        # Older clients ignore the new selector and render the page instead.
        if not isinstance(args["skill_image"], dict) or result.get("skill_image") != args["skill_image"]:
            raise ValueError("This client cannot preview that installed image. Refresh the canvas.")
        if "crop" in args:
            result.update(await asyncio.to_thread(_check_skill_crop, args, result))
    image = result.pop("png", None)
    if image:
        result["_images"] = [{"data": image, "mime": "image/png"}]
    return result


async def _wait_generation(args: dict) -> dict:
    timeout = max(1, min(int(args.get("timeout_s") or WAIT_MAX_S), WAIT_MAX_S))
    from .. import product_packaging
    payload = await submit_command("wait_generation", {**args, "timeout_s": timeout}, PROJECT.get(), timeout + 15)
    # #963: the placed anchor image shape (image 1 of a packaging turn) is what the plan gate binds to.
    product_packaging.record_wait(payload)
    from .. import multi_angle
    multi_angle.record_wait(payload)
    # #1072: attach job_id / shape_id / prompt / label so ask_user options cannot
    # be remapped by completion order or positional index.
    try:
        from ...bot.generation_bind import annotate_wait_generation_results, current_turn_blocks
        if isinstance(payload, dict):
            payload = annotate_wait_generation_results(payload, current_turn_blocks())
    except Exception:  # noqa: BLE001 — annotation must never fail the wait
        pass
    return payload


def _running_feature(action: str, args: dict) -> str | None:
    """Feature whose model actually runs. Refs and a base image run on image_edit (#133)."""
    if action == "generate_image" and (args.get("refs") or args.get("base")):
        return "image_edit"
    return tool_feature(action)


def _fallback_choice(action: str, args: dict, failed: str) -> dict | None:
    """#236: one backup from the #133 table, never the model that just failed.

    The table's model for this task is the backup when it is a different model.
    When that model is the one that failed, the backup is the feature default
    (the table's 通用 row, and the same stand-in #133 uses when a table model
    cannot run). None when both are the model that failed: do not submit it again.
    """
    failed = str(failed or "")
    feature = _running_feature(action, args)
    if not feature or not failed:
        return None
    clean = {k: v for k, v in args.items() if k not in ("model", "edit_model", "auto_model", "fallback_for")}
    pin = _skill_row(action, clean)
    if pin:
        return _skill_fallback(clean, pin, failed)
    primary = _auto_choice(action, clean)
    if not primary:
        return None
    cfg = load_config()["features"][feature]
    ids = {m["id"] for m in cfg["models"]}
    default = cfg["default"]
    # #872: if the registered Flare fallback itself failed, do not bounce back to Sunburst
    from ..auto_models import registered_runtime_fallback
    registered_fb = registered_runtime_fallback(feature, primary, ids)
    if registered_fb and failed == registered_fb:
        log.warning("#872: registered fallback %s also failed; not retrying primary %s", failed, primary.get("model"))
        return None
    # #872/#873: runtime table fallback (Sunburst → Flare) only for Auto rows, never manual picks (#236 confirm path).
    row_fb = table_runtime_fallback_choice(feature, primary, failed, ids) if args.get("auto_model") else None
    if row_fb:
        if action == "generate_image" and (clean.get("refs") or clean.get("base")):
            row_fb = {**row_fb, "edit_model": row_fb["model"]}
        if feature == "image_edit" or primary.get("category") == "masked":
            row_fb = {**row_fb, "edit_model": row_fb["model"]}
        return row_fb
    table_model = primary["model"]
    if table_model in ids and table_model != failed:
        target = table_model
        why = {"zh": f"{failed} 调用失败，按对应表改用备用模型：{primary['reason']['zh']}",
               "en": f"{failed} failed, so the table's fallback was used: {primary['reason']['en']}"}
    elif default in ids and default != failed:
        target = default
        why = {"zh": f"{failed} 调用失败，按对应表改用默认备用模型",
               "en": f"{failed} failed, so the table's default fallback model was used"}
    else:
        return None
    choice = {"model": target, "auto": True, "category": "fallback", "fallback": failed, "reason": why}
    if action == "generate_image" and (clean.get("refs") or clean.get("base")):
        choice["edit_model"] = target
    return choice


def _same_model_block(model: str) -> dict:
    """#236: a paid submit is never repeated on the model that just failed."""
    log.warning("refusing to submit %s again after it failed", model)
    return {"status": "failed", "model": model, "same_model_retry": False,
            "error": f"the same model was not submitted again: {model}",
            "note": f"没有用 {model} 再次提交。/ Did not submit {model} again."}



def _skill_row(action: str, args: dict) -> dict | None:
    """#708: the skill's pinned row when this call runs on that row's feature and names no model.

    A dual t2i/edit pin (model + edit_model) also matches image_edit when a
    reference or base is present, so a text_to_image pin can still apply.

    #948: youtube-channel-banner pins its model and size, so an agent-passed
    model is ignored and the pin still applies (the reason stays the skill-pin
    wording, not 「你指定了这个模型」). Other skills keep the user-named-wins rule.
    """
    pin = skill_pin(args.get("skill"))
    if not pin:
        return None
    skill = str(args.get("skill") or "")
    if named_or_none(args.get("model")) and skill != "youtube-channel-banner":
        return None
    feature = _running_feature(action, args)
    if feature == pin.get("feature"):
        return pin
    if feature == "image_edit" and pin.get("edit_model"):
        return pin
    return None


def _edit_ids() -> set:
    return {m["id"] for m in load_config()["features"]["image_edit"]["models"]}


def _t2i_ids() -> set:
    return {m["id"] for m in load_config()["features"]["text_to_image"]["models"]}


def _pin_target(pin: dict, args: dict) -> tuple[str, bool, set]:
    """Pinned model id, whether it is an edit submit, and the catalog it must be in."""
    feature = _running_feature("generate_image", args)
    if feature == "image_edit" and pin.get("edit_model"):
        return str(pin["edit_model"]), True, _edit_ids()
    if pin.get("feature") == "text_to_image" or feature == "text_to_image":
        return str(pin["model"]), False, _t2i_ids()
    return str(pin["model"]), True, _edit_ids()


def _skill_choice(args: dict, pin: dict) -> dict:
    skill = str(args.get("skill"))
    model, as_edit, catalog = _pin_target(pin, args)
    if model not in catalog:
        # #712: never a silent switch to the feature default
        log.error("skill %s pins %s, which is not in the catalog; not submitting", skill, model)
        return {"model": model, "auto": True, "category": "skill_unregistered", "skill": skill,
                "reason": {"zh": f"{skill} 固定的模型 {model} 不在模型列表里", "en": f"{model} pinned by {skill} is not in the model catalog"}}
    choice = {"model": model, "auto": True, "category": "skill", "skill": skill,
              "resolution": pin.get("resolution"), "ratio": pin.get("ratio"), "reason": skill_pin_reason(skill)}
    if as_edit:
        choice["edit_model"] = model
    return choice


def _skill_fallback(args: dict, pin: dict, failed: str) -> dict | None:
    """#708: the pinned fallback runs only after the pinned model failed; anything else is not switched."""
    skill = str(args.get("skill"))
    fb = pin.get("fallback")
    if failed != pin["model"] or not fb or fb == failed:
        return None
    if fb not in _edit_ids():
        log.error("skill %s fallback %s is not in the catalog; not submitting", skill, fb)
        return None
    log.warning("skill %s: %s failed; falling back to %s", skill, failed, fb)
    # #825: same skill-pin wording as a successful pin; pill_tooltip adds 「 · 首选…改用…」
    return {"model": fb, "auto": True, "category": "skill_fallback", "skill": skill, "fallback": failed, "edit_model": fb,
            "resolution": pin.get("resolution"), "ratio": pin.get("ratio"),
            "reason": skill_pin_reason(skill)}


def _exact_skill_missing_ref(args: dict) -> bool:
    """True when a pinned EXACT skill is called with no refs/base.

    The pin is image_edit only. Do not fall through to text-to-image or Qwen.
    """
    from ..skill_size import EXACT_SKILLS
    skill = str(args.get("skill") or "")
    if skill not in EXACT_SKILLS or not skill_pin(skill):
        return False
    return not (args.get("refs") or args.get("base"))


def _need_person_photo_block() -> dict:
    why = "请上传一张人物照片"
    return {
        "status": "failed",
        "submitted": False,
        "generation_succeeded": False,
        "error": why,
        "note": why,
        "user_message": why,
    }


def _exact_skill_pin(args: dict) -> dict | None:
    """Registered skill pin when an EXACT_SKILLS Auto call has refs/base.

    Without refs/base the call is refused (see _exact_skill_missing_ref).
    The pin row itself is not modified.
    """
    from ..skill_size import EXACT_SKILLS
    if str(args.get("skill") or "") not in EXACT_SKILLS:
        return None
    if named_or_none(args.get("model")):
        return None
    if not (args.get("refs") or args.get("base")):
        return None
    return skill_pin(args.get("skill"))


# #920: pins whose run keeps the canvas apply_generate set (width/height/size_lock).
# clothing-swap follows image 1 (e.g. 3:4 1536×2048); studio-model keeps the
# 3:4 1536×2048 canvas it had while unpinned on main d3f5ca4b. Every other pin
# (ai-model, pose-fission, product-to-packaging, cover-design-director,
# youtube-channel-banner, portrait-studio) keeps the d3f5ca4b drop of incoming size keys.
# product-to-packaging, cover-design-director, youtube-channel-banner, and
# portrait-studio are intentionally not in this set; they still get the
# ratio-only 2k fill below after those keys are dropped.
_PIN_KEEPS_SIZE = frozenset({"clothing-swap", "studio-model"})

# Ratio-only 2k fill (no width/height/resolution): studio-model, product-to-packaging,
# cover-design-director, youtube-channel-banner, and portrait-studio. Sunburst has no
# size/width/height params, only aspect_ratio + resolution (1k/2k/4k). Fill
# edit_resolution 2k and keep the given ratio (portrait-studio's pin also names
# ratio 3:4). Do not invent exact pixels: 2k 3:4 natively outputs 1664×2224, not
# 1536×2048. Explicit width/height/resolution are left untouched.
_RATIO_ONLY_2K_SKILLS = frozenset({
    "studio-model", "product-to-packaging", "cover-design-director",
    "youtube-channel-banner", "portrait-studio",
})

# #959: the quote must run the same _pin_args post-processing as the submit for these
# skills, because their per-image plan supplies the ratio the ratio-only 2k fill needs.
# Scope is product-to-packaging in this card; other pinned skills keep their previous
# quote inputs (portrait-studio already matched: its pin names resolution itself).
_QUOTE_PIN_POSTPROCESS_SKILLS = frozenset({"product-to-packaging"})


def _pin_args(args: dict, choice: dict) -> dict:
    # Always drop Auto model keys. Drop size_lock / exact pixels unless the pin is
    # in _PIN_KEEPS_SIZE and names no resolution/ratio itself (pose-fission 2k 3:4
    # must not be forced to a skill canvas; ai-model stays as on d3f5ca4b).
    drop = ["model", "auto_model"]
    keeps = str(choice.get("skill") or "") in _PIN_KEEPS_SIZE and not (choice.get("resolution") or choice.get("ratio"))
    if not keeps:
        drop += ["size_lock", "size_candidates", "width", "height"]
    args = {k: v for k, v in args.items() if k not in drop}
    if "edit_model" in choice:
        args["edit_model"] = choice["edit_model"]
    else:
        args.pop("edit_model", None)
        args["model"] = choice["model"]
        args["auto_model"] = True
    if choice.get("resolution"):
        args["edit_resolution"] = choice["resolution"]
    if choice.get("ratio"):
        args["ratio"] = choice["ratio"]
    # portrait-studio landscape follow-up: keep 4:3 after the skill pin's 3:4.
    override = args.pop("_ratio_override", None)
    if override:
        args["ratio"] = override
    # Ratio-only studio-model / product-to-packaging / cover-design-director /
    # youtube-channel-banner / portrait-studio (no width/height/resolution):
    # fill resolution 2k and keep the given aspect ratio (portrait-studio's
    # pin already names resolution 2k and ratio 3:4). Sunburst is submitted as
    # resolution + aspect_ratio, not exact pixels. An explicit size or
    # resolution is left untouched. Other skills are not filled.
    if (
        str(choice.get("skill") or "") in _RATIO_ONLY_2K_SKILLS
        and args.get("ratio")
        and not (args.get("width") or args.get("height")
                 or args.get("resolution") or args.get("edit_resolution"))
    ):
        args["edit_resolution"] = "2k"
    # P1 hotfix (#911): a Sunburst pin cannot submit exact pixels (only aspect_ratio + 1k/2k/4k),
    # so its size lock is checked as ratio <= 1% and long side >= target, not exact pixels.
    from ..skill_size import RATIO_MODE, is_sunburst
    if keeps and args.get("size_lock") and is_sunburst(args.get("edit_model") or args.get("model")):
        args["size_lock_mode"] = RATIO_MODE
    else:
        args.pop("size_lock_mode", None)
    return args


def _unregistered_block(choice: dict) -> dict:
    return {"status": "failed", "model": choice["model"], "error": choice["reason"]["en"],
            "note": f"没有提交：{choice['reason']['zh']}。/ Not submitted: {choice['reason']['en']}."}


def registered_ids(action: str) -> set[str]:
    """#734: model ids the catalog registers for this tool's feature (empty when the tool has no model feature)."""
    feature = tool_feature(action)
    if not feature:
        return set()
    feats = load_config()["features"]
    return {m["id"] for m in (feats.get(feature) or {}).get("models") or []}


def unregistered_model(action: str, args: dict) -> str:
    """#734: the agent-passed model when the catalog does not register it for this tool, else ''."""
    # A skill row's declared exact-size model is not on the curated dropdown; keep it.
    if args.get("exact_size_pin"):
        return ""
    model = named_or_none(args.get("model")) or ""
    if not model or not tool_feature(action):
        return ""
    return "" if model in registered_ids(action) else model


def _unregistered_reason(model: str) -> dict:
    return {"zh": f"{model} 不是已注册的模型，已改用自动选择",
            "en": f"{model} is not a registered model, so Auto picked the model instead"}


def _current_user_text() -> str:
    """The user's own words for this turn, when generate_image runs inside a chat turn."""
    chat_id = BOT_CHAT_ID.get()
    if not chat_id:
        return ""
    try:
        from ..paid_guard import TURNS
        guard = TURNS.get(chat_id)
    except Exception:
        return ""
    return str((guard.goal_text if guard else "") or "")


def select_model(action: str, args: dict, catalog: dict | None = None, cfg: dict | None = None,
                 user_text: str | None = None) -> dict | None:
    """Single model-selection entry used by every route.

    Order: skill pin → exact-size (EXACT_SKILLS) → Auto table.
    A missing person photo for a pinned exact skill is a ``block``. Exact-size
    refusal is also a ``block``. Helpers (``_skill_choice``, ``linkedin_decision``,
    the Auto table) are only reached from here.
    """
    return _select_model(action, args, catalog=catalog, cfg=cfg, user_text=user_text)


def _select_model(action: str, args: dict, catalog: dict | None = None, cfg: dict | None = None,
                  user_text: str | None = None) -> dict | None:
    text = user_text if user_text is not None else _current_user_text()
    if action == "generate_image" and args.get("exact_size_pin"):
        # bot/skill_output.pin_exact_size filled the row's declared exact-size model.
        edit = named_or_none(args.get("edit_model"))
        model = edit or named_or_none(args.get("model")) or ""
        if model:
            choice = {"model": model, "auto": True, "category": "skill_size",
                      "skill": str(args.get("skill") or ""),
                      "reason": {"zh": "技能按精确像素提交", "en": "the skill submits the exact pixel size"}}
            if edit:
                choice["edit_model"] = edit
            return relabel_agent_filled_choice(choice, args, text)
    if action == "generate_image" and _exact_skill_missing_ref(args):
        return {"block": _need_person_photo_block(), "category": "need_person_photo", "auto": True}
    named = named_or_none(args.get("model"))
    if action == "generate_image" and requests_gif(args):
        # #825: GIF / 动图 is text-to-image on GPT Image 2.6. Checked before refs, which otherwise
        # become an image_edit (edit has no gif) or could be read as a video.
        return relabel_agent_filled_choice(gif_choice(named or "", bool(args.get("refs") or args.get("base"))), args, text)
    if action == "generate_image" and requests_svg(args):
        # #826: SVG is 2.6 text-to-image, n=1. Edit and references are refused. Checked before the
        # reference branch, which would otherwise select an edit model.
        blocked = svg_block(args)
        if blocked:
            return {"model": "", "auto": True, "category": "svg_rejected", "svg_error": blocked, "reason": blocked["reason"]}
        return relabel_agent_filled_choice(svg_choice(named or ""), args, text)
    if action == "generate_image" and not args.get("exact_size_pin"):
        # Before a skill pin and before the 2+ ref shortcut, so every skill follows
        # the same rule. An exact-pixel pin (the user asked for pixels) already returned.
        dense = dense_typography_choice(args, text)
        if dense:
            return relabel_agent_filled_choice(dense, args, text)
    pin = _skill_row(action, args)
    if pin:
        return relabel_agent_filled_choice(_skill_choice(args, pin), args, text)
    from ..skill_size import EXACT_SKILLS, linkedin_decision
    # A missing catalog must not be treated as {}. That would make unpinned
    # exact-size skills look like they have no eligible model and get blocked.
    # _price_call and local_llm fallback call _auto_choice without a catalog.
    if action == "generate_image" and args.get("skill") in EXACT_SKILLS and catalog is not None:
        decision = linkedin_decision(args, catalog, cfg or load_config())
        if decision.get("block"):
            return {"block": decision["block"], "category": "skill_size_block", "auto": True}
        choice = dict(decision["choice"])
        choice["_exact_args"] = decision["args"]
        return relabel_agent_filled_choice(choice, args, text)
    return relabel_agent_filled_choice(_auto_table_choice(action, args, cfg, schemas=catalog), args, text)


def _auto_choice(action: str, args: dict, catalog: dict | None = None, cfg: dict | None = None) -> dict | None:
    """Compatibility wrapper. Every pick goes through select_model."""
    return select_model(action, args, catalog=catalog, cfg=cfg)


def quote_route(action: str, args: dict, user_text: str | None = None, catalog: dict | None = None,
                position: int | None = None) -> tuple[str, dict] | None:
    """#910: the model a paid call will actually run on and the inputs to price it with, so a quote card names and
    prices the routed model (not the dearest model of the feature). Same pick as the tool: an unregistered model
    falls back to Auto (#734), refs/base run on image_edit, a skill pin brings its resolution/ratio. The references
    are counted as `images` (base first, then refs, as src/generate.ts sends them): WaveSpeed prices every input
    image of a 2.6 edit (+$0.015 each). None when the call is refused or no model can be picked.

    #959 `position`: the step's 0-based place in a quoted multi-image plan. The validated preview then carries
    that image's virtual number (ratio/role like the real submit) instead of always previewing image 1.
    """
    if not isinstance(args, dict):
        return None
    clean = dict(args)
    multi_meta = None
    quoted_plan = None
    quoted_snapshot = None
    if action == "generate_image":
        # #956 / #957: same validation as the tool; quotes use validated actual params.
        from ..bot_turns import resolve_loose_refs
        from ..skill_param_guard import prepare_for_quote
        try:
            clean = resolve_loose_refs(clean, BOT_CHAT_ID.get() or "")
        except ValueError as exc:
            return "", {"param_blocked": {
                "status": "error", "kind": "invalidReference", "error": str(exc),
                "submitted": False, "generation_succeeded": False,
            }}
        validated, blocked = prepare_for_quote(clean, BOT_CHAT_ID.get() or "", position)
        if blocked is not None:
            return "", {"param_blocked": blocked}
        clean = validated
        from .. import multi_angle
        clean, blocked_multi = multi_angle.prepare(clean)
        if blocked_multi is not None:
            return "", {"param_blocked": blocked_multi}
        multi_meta = clean.pop("_multi_angle", None)
        clean.pop("multi_angle_stage", None)
        clean.pop("composition_id", None)
        clean.pop("composition_plan", None)
        if isinstance(multi_meta, dict):
            quoted_plan = multi_meta.get("composition_plan")
            snap = multi_meta.get("setup_snapshot")
            if isinstance(snap, dict):
                quoted_snapshot = snap
    if unregistered_model(action, clean):
        clean = {k: v for k, v in clean.items() if k not in ("model", "auto_model")}
    # Use the live/cached WaveSpeed catalog so exact-size skills (before-after, …)
    # take the same skill_size path as generate_image. Tests and a warmed Full App
    # fill wavespeed.cached_models(); callers may also pass catalog= explicitly.
    if catalog is None:
        from ..wavespeed import cached_models
        catalog = cached_models() or None
    text = user_text if user_text is not None else _current_user_text()
    choice = select_model(action, clean, catalog=catalog, user_text=text) or {}
    if choice.get("block") or choice.get("svg_error"):
        return None
    if (action == "generate_image" and choice.get("category") in ("skill", "skill_fallback")
            and str(clean.get("skill") or "") in _QUOTE_PIN_POSTPROCESS_SKILLS):
        # #959: the submit runs _pin_args after the image lock; the quote prices the same args.
        # product-to-packaging's lock sets ratio 3:4/4:3 and the pin then fills the 2k tier;
        # skipping this priced every image at the 1k default.
        clean = _pin_args(clean, choice)
    model = str(choice.get("edit_model") or choice.get("model") or "")
    if not model:
        return None
    if multi_meta is not None:
        multi_angle.apply_audit_mode(clean, multi_meta)
        size_block = multi_angle.validate_provider_size(clean, multi_meta, model, catalog)
        if size_block is not None:
            return "", {"param_blocked": size_block}
    inputs = {k: v for k, v in clean.items() if k not in ("refs", "base", "ref_modes", "model", "auto_model", "edit_model")}
    if clean.get("edit_resolution") and not clean.get("resolution"):
        # #959: src/generate.ts sends a pinned edit tier as `resolution` (shape.meta.editResolution),
        # which is the field the price table reads. Map it exactly like the submit does.
        inputs["resolution"] = clean["edit_resolution"]
    if choice.get("resolution"):
        inputs["resolution"] = choice["resolution"]
    if choice.get("ratio"):
        inputs["ratio"] = choice["ratio"]
    # Clothing-swap (and studio-model) keep canvas width/height (e.g. 1536x2048).
    # build_payload snaps that long edge via resolution_from_inputs (same as main);
    # a size string such as 1536*2048 is not used to infer a tier (WaveSpeed default 1k).
    # The quote uses that same function (no duplicate snap).
    if not inputs.get("resolution"):
        from ..gif_image import EDIT_25, GIF_EDIT, GIF_T2I, T2I_25
        if model in GIF_EDIT or model in GIF_T2I or model in EDIT_25 or model in T2I_25:
            from ..wavespeed import resolution_from_inputs
            tier = resolution_from_inputs(inputs, ["1k", "2k", "4k"])
            if tier:
                inputs["resolution"] = tier
    if action == "generate_image":
        refs = ([clean["base"]] if clean.get("base") else []) + [r for r in (clean.get("refs") or []) if r]
        if refs:
            inputs["images"] = [f"ref-{i + 1}" for i in range(len(refs))]
    # #953: display-only payload for the quote card; plan_quote pops this before pricing.
    inputs["_model_choice"] = {k: v for k, v in choice.items() if k != "_exact_args"}
    # Display/persistence only. plan_quote pops this before pricing. Not a provider field.
    if quoted_plan:
        inputs["_quoted_plan"] = quoted_plan
    # Same display/persistence channel as the plan. plan_quote pops this before pricing.
    if quoted_snapshot:
        inputs["_quoted_snapshot"] = quoted_snapshot
    return model, inputs


def _auto_table_choice(action: str, args: dict, cfg: dict | None = None, schemas=None) -> dict | None:
    """#133 Auto table only. Not a public entry — select_model runs pin and exact-size first."""
    feature = tool_feature(action)
    if not feature:
        return None
    named = named_or_none(args.get("model"))
    cfg = cfg or load_config()
    if action == "generate_image" and (args.get("refs") or args.get("base")):
        # refs/base run on image_edit (src/generate.ts). Auto (#133 ruling): 2+ refs -> the multi-reference row,
        # else the edit default. A user-named (text-to-image) model keeps the page's edit default as before.
        refs = len(args.get("refs") or [])
        if not named and refs >= 2:
            multi = load_table()["image_edit"]["multi_reference"]
            ids = {m["id"] for m in cfg["features"]["image_edit"]["models"]}
            model, failed = registered(multi, ids, "image_edit/multi_reference")  # #712: no silent fallback
            out = {"model": model, "auto": True, "category": "multi_reference", "edit_model": model,
                   "reason": {"zh": multi["zh"].format(n=refs), "en": multi["en"].format(n=refs)}}
            return {**out, "fallback": failed} if failed else out
        if named:
            reason = {"zh": f"你指定了 {named}，但带参考图时走图片编辑，用的是它的默认模型",
                      "en": f"you named {named}, but references run on image editing, which uses its default model"}
        else:
            reason = {"zh": "只有 1 张参考图（或底图），用图片编辑的默认模型就够了",
                      "en": "there is one reference (or base) image, which the image-edit default model handles"}
        default = cfg["features"]["image_edit"]["default"]
        out = {"model": default, "auto": not named, "category": "references", "reason": reason}
        # #974: a size-locked refs call (a skill with a declared canvas) must tell the page which
        # image_edit model to run. Without edit_model the page's size-lock branch falls back to the
        # text-to-image workflow id and the edit submit is rejected as an unknown image_edit model.
        if not named and args.get("size_lock"):
            out["edit_model"] = default
        return out
    masked = action in (load_table()[feature].get("masked") or {}).get("tools", [])
    # #1148: Output lock (size_lock + exact width/height, or a ratio) is part of the Auto pick.
    return choose(feature, str(args.get("prompt") or ""), named, cfg, masked=masked,
                  size_lock=bool(args.get("size_lock")), width=args.get("width"),
                  height=args.get("height"), ratio=args.get("ratio"), schemas=schemas)


def _tool(description: str, properties: dict, required: list[str] = (), **relay) -> dict:
    return {"description": description, "inputSchema": _schema(properties, required), "relay": relay}


_ROW_INPUTS = {
    "row_direction": {"type": "string", "enum": list(_ROW_DIRECTIONS), "description":
        "Default horizontal reads each row left to right. For centered stacks set vertical to read each column "
        "top to bottom as one record, columns left to right. For stacks sharing a left or right text box edge "
        "within one page pixel, use vertical_left or vertical_right respectively. Applies to both frames by default."},
    "match_row_order": {"type": "boolean", "description":
        "For expected_csv, expected_rows or compare_rows_to, set true to compare each row by position "
        "in display order, including keys. Unique keys still required. Default matches by key in any order."},
    "row_key_columns": {"type": "integer", "minimum": 1, "maximum": 35, "description":
        "For expected_csv, expected_rows or compare_rows_to, match rows by this many leading cells (default 1). "
        "Use 2 for repeated names with distinct sizes. Keys must be unique. Each source key needs a value."},
    "expected_csv": {**_schema({"id": {"type": "string"}, "path": {"type": "string"},
                                "has_header": {"type": "boolean"}}, ["id", "path", "has_header"]),
        "description": "Instead of expected_rows, check ids against an installed skill's complete CSV "
        "(relative path, up to 8 pages and 12000 UTF-16 units). Skip the first row only if has_header. "
        "Same limits and keys as expected_rows. csv_sha256 identifies the UTF-8 source text."},
    "expected_rows": {"type": "array", "minItems": 1, "maxItems": 18,
        "items": {"type": "array", "minItems": 2, "maxItems": 36,
                  "items": {"type": "string", "minLength": 1, "maxLength": 160}},
        "description": "Check selected text ids on one frame against complete rows copied from the brief "
        "(36 single-line cells total at most). Each row starts with its key followed by values "
        "in display order. Same comparison as compare_rows_to, but source_frame is null and source "
        "cells have text only. Do not combine the two."},
}


SPECS: dict[str, dict] = {
    "get_canvas": _tool(
        "List the open project: pages, the current page's frames and shapes (id, type, name or text, "
        "rounded page bounds x/y/width/height, page_origin {x,y} when the layer origin differs from x/y, "
        "parent, ca-shape kind (arrows are paths), editable text align/auto_size/font (requested family)/font_size/font_weight/line_height/letter_spacing/text_color/text_stroke, image or video URL and original pixel size, "
        "image crop (normalized left/top/right/bottom on the original as in place_image, omitted for an untrimmed default), "
        "flip_x/flip_y when mirrored, generation prompt, the text of "
        "imported PDF pages), the selection, the linked "
        "brand kit and running generations. page selects another page by id or name. "
        "ids restricts shapes to matching IDs on that page. If next_offset is present, repeat with the "
        "same page and filters and offset=next_offset for more shapes. Restart after edits. "
        "A ca-text name is a preview (text_truncated when shortened). Before replacing long copy, "
        "use ids=[one ca-text id] and text_offset=0 alone on that page. Concatenate shapes[0].text "
        "using text_offset=shapes[0].next_text_offset until absent (UTF-16 units). Never replace from a preview. "
        "On measured ca-text layers directly inside a frame, text_box_overflow reports how far the box "
        "extends beyond each affected frame edge (left, top, right, bottom) in rounded pixels. "
        "Inspect the frame to confirm visible clipping. "
        "Optional text_box_overlaps lists up to 8 pairs of text IDs with intersecting bounds in the "
        "same frame in this batch. Check with view_canvas before adjusting; overlap can be intentional. "
        "Row checks report text_box_overlap_count for all selected pairs that intersect, across pages. "
        "text_box_overflow_count counts selected boxes beyond frame edges. text_box_overflows gives up to "
        "8 examples with layer id and edge distances in pixels. Inspect with view_canvas even if rows_match. "
        "If examples are incomplete, inspect smaller groups of neighboring rows. "
        "With export_revisions_for, return only the specified artboards' ids, sizes and content revisions.",
        {"page": {"type": "string"}, "ids": _IDS, "offset": {"type": "integer", "minimum": 0},
         "row_cursor": {"type": "string", "description":
             "Continue text_rows, expected_csv, compare_rows_to or expected_rows with the same arguments and next_row_cursor. "
             "Read all pages before editing. rows_match and matching_rows cover the full selection. "
             "Restart from the first page after edits."},
         "text_rows": {"type": "boolean", "description":
             "With ids of 2–36 short single-line ca-text layers directly in one frame. Optional page and row_cursor. "
             "Returns text_rows of {id,text,x,y} by page box position, top to bottom then left to right by default. "
             "Include all cells of each selected row. Check wrapping and ambiguous alignment with view_canvas."},
         **_ROW_INPUTS,
         "source_row_direction": {"type": "string", "enum": list(_ROW_DIRECTIONS), "description":
             "Only with compare_rows_to. Override row_direction for the source frame when records change "
             "between rows or differently aligned stacks. Keep cell order within each record."},
         "compare_rows_to": {"type": "array", "items": _ID, "minItems": 2, "maxItems": 36, "description":
             "Source text IDs (2–36). Supply 1–36 distinct target ids on another frame on the same page. "
             "Select all cells in each single-line row. A target key alone is reported as a difference. "
             "Match by leading key cells, "
             "compare exact cell text in any row order unless match_row_order is true. Returns rows_match, matching_rows "
             "and row_differences with source and target cells (empty if absent). Selected rows only."},
         "html_download": {"type": "boolean", "description":
             "Use true with ids=[one ca-html id] and optional page only. Returns page and html_download "
             "{id, bytes, sha256} for the current toolbar download, without saving or running it. "
             "Compare the same page and id before and after reopening. Not proof of appearance or save success."},
         "find_skill_image": {**_SKILL_IMAGE, "description":
             "Locate the installed skill image by local source in 1–12 frame ids. Only ids and optional page. "
             "Returns image_hits in frame order, each with frame and matching image layer ids (empty if absent). "
             "Includes copies, crops and obscured layers. This checks source identity, not visibility or pixel fidelity."},
         "required_text": {**_REQUIRED_TEXT, "description":
             "Check required copy across 1–12 frame ids, optional page and preview_width. Each text_coverage row lists "
             "editable layer counts in query order. exact counts whole plain-text matches including case and "
             "spaces. partial counts other layers containing the string, even if negated. Includes obscured "
             "layers. With preview_width and multiple frames, only_here and also_elsewhere list zero-based "
             "exact term indices by descending font_px. Any exact or partial mention in another selected "
             "frame puts a term in also_elsewhere. No OCR. Up to 128 UTF-16 units per string."},
         "find_text": {"type": "string", "description":
             "Find a nonblank literal substring (case sensitive, up to 512 UTF-16 units) in editable text "
             "within 1–12 frame ids on one page. Optional page and preview_width. Returns text_hits in frame order, "
             "each with frame and matching layer ids (empty if absent). Includes obscured layers. "
             "No OCR or matches across layers. Check the actual rendering separately."},
         "exclude_hidden": {"type": "boolean", "description":
             "With required_text or find_text, set true to omit editor-hidden and zero-opacity layers, "
             "including inherited hiding. Returns exclude_hidden=true. Default searches all layers. "
             "Does not detect clipping, occlusion or transparent paint. Check pixels separately."},
         "preview_width": {"type": "integer", "minimum": 64, "maximum": 512, "description":
             "Scale each frame to this width. With required_text, text_coverage.font_px lists the minimum "
             "nominal size across exact layers per term, null if none. With find_text, text_hits.font_px "
             "gives the minimum matched size per layer id. Optional single_line_shortfall_px maps measured "
             "non-hidden fixed-width plain text IDs to extra pixels needed for the entire label on one line "
             "at preview width. Zero means estimated fit, omitted means unverified. "
             "Optional nearest_edge gives the smallest signed gap_px, "
             "side and id among measured matches in the frame, including groups but not nested frames. Negative means overhang. "
             "nearest_edge always skips hidden and zero-opacity layers (including inherited opacity). "
             "It does not detect occlusion. Omitted for missing geometry or limited space. Check view_canvas at this thumbnail_width."},
         "compare_text_to": {"type": "string", "description":
             "Source ca-text id. Supply ids of 1–12 other distinct ca-text layers on the same page. "
             "Compare their entire plain text including whitespace and line breaks, ignoring styling. "
             "Returns text_source and per-id text_matches, with first_difference (UTF-16 offset) on mismatch. "
             "Use separate text_offset reads for the copy. No pagination or revisions in this request."},
         "text_offset": {"type": "integer", "minimum": 0}, "export_revisions_for": _IDS}),
    "view_canvas": _tool(
        "Preview an installed image before placement with skill_image {id, path} without ids. "
        "Use its source_width and source_height for an optional pixel crop. For a single skill_image crop, "
        "reuse source_bounds as place_image.keep_visible or an exact crop on that same source. Still preview only. "
        "Preview one attached image with ids=['loose:0'] before placement. For a crop use the original "
        "pixel dimensions from that preview. Mix an upload and canvas shapes only with contact_sheet and tile_crops. "
        "Otherwise render real pixels of the current page (default), of some shapes or frames (ids), so you can "
        "see layout and results. max_px caps the long side (default 1024). For one crop-ready id, use "
        "source_width and source_height from the overview for crop coordinates, not preview or bounds size. "
        "With crop, use the source selector above or one upright "
        "artboard or static project image id and an integer-pixel rectangle from its top left. Use 1x "
        "artboard coordinates or the image's original pixels (get_canvas pixels, not displayed width/height). "
        "An uncropped, unflipped image shows source detail alone. Use its artboard for the layout. "
        "Crop happens before scaling to max_px and saves no export. "
        "To check callout alignment, compare matching crops of the "
        "unmarked source and the artboard at the target detail. For a mark on plain paper, crop tightly to its placed rectangle and set crop.contrast_against to "
        "the background #RRGGBB. contrast_margins_px counts clear pixels per side at 1x before scaling "
        "(any RGB channel differs by at least 64 after compositing, null if none). For crops at least "
        "3x3, contrast_grid_pct gives the percentage of such pixels within each cell of a 3x3 grid, "
        "rows top to bottom, columns left to right. Rounded to 0.1%, measured before preview scaling. "
        "If absent, coverage is unknown. Check zero edges "
        "against the original for cut strokes; intentional bleed is fine.",
        {"ids": _IDS, "skill_image": _SKILL_IMAGE, "max_px": {"type": "integer"},
         "skill_images": {"type": "array", "items": _SKILL_IMAGE, "minItems": 2, "maxItems": 6,
             "description": "With contact_sheet=true, compare 2–6 distinct whole installed images in order. "
             "Use {id, path} per image, optionally max_px and tile_width. No ids, crops or skill_image. "
             "Each tile echoes skill_image and the original source dimensions."},
         "thumbnail_px": {"type": "integer", "minimum": _MIN_THUMBNAIL, "maximum": _MAX_THUMBNAIL, "description":
             "For a whole preview only (no crop or contact_sheet), also return a smaller second image "
             "with this long edge and thumbnail.width/height. In color, omitted if already small enough."},
         "check_palette": {"type": "array", "minItems": 1, "maxItems": 8, "uniqueItems": True,
             "items": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
             "description": "Measure approved flat colors on one preview or crop without thumbnails or contact sheets. "
             "palette.exact_pixels counts fully opaque matches in the preview PNG, before JPEG. Check opaque_pixels "
             "and dimensions. Low-color artwork may include largest_other. Returns unverified for ICC or high depth. "
             "Scaling, transparency and antialiasing affect counts. Verify placement and the final export separately."},
         "thumbnail_width": {"type": "integer", "minimum": _MIN_THUMBNAIL, "maximum": _MAX_THUMBNAIL, "description":
             "For a fixed viewing width, use instead of thumbnail_px. Return the whole preview plus a "
             "second image at this width, preserving aspect ratio. In color, omitted if already this narrow or "
             "narrower. Tall thumbnails can be narrower to fit the planner long-edge limit. "
             "Check actual thumbnail.width/height. No crop or contact_sheet."},
         "thumbnail_only": {"type": "boolean", "description":
             "With thumbnail_width or thumbnail_px return only the thumbnail and its actual dimensions. "
             "Never enlarges. Tall previews can be narrower to fit the agent's long-edge limit. "
             "Read the returned dimensions before requesting the overview. Does not clear prior context."},
         "thumbnail_background": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$", "description":
             "For a skill_image or one loose:N with thumbnail_only=true or thumbnail_sampling=compare, "
             "composite transparency on this solid "
             "color before scaling and grayscale. Returns thumbnail.background. Opaque pixels stay opaque."},
         "thumbnail_overlays": {"type": "array", "minItems": 1, "maxItems": 8,
             "items": {"type": "object", "additionalProperties": False, "required": ["x", "y", "width", "height"],
                       "properties": {k: {"type": "integer", "minimum": 0 if k in ("x", "y") else 1, "maximum": 2048}
                                      for k in ("x", "y", "width", "height")}},
             "description": "With thumbnail_width and thumbnail_only=true on a single image or frame, simulate "
             "localized UI controls as gray rectangles in preview pixels from top left. Use exact preview width, "
             "stay inside the preview, leave artwork visible. Returns thumbnail.overlays. No other simulation."},
         "thumbnail_insets": {"type": "object", "additionalProperties": False,
             "properties": {edge: {"type": "integer", "minimum": 0, "maximum": 2048}
                            for edge in ("top", "right", "bottom", "left")},
             "description": "With thumbnail_width and thumbnail_only=true, mask specified edge strips in gray "
             "after scaling on one frame, image or upload. Use actual UI coverage in preview pixels, at least one positive edge. Returns "
             "thumbnail.insets. Requires exact output width and visible interior. No other simulation."},
         "thumbnail_squint": {"type": "boolean", "description":
             "With thumbnail_only=true, blur the opaque thumbnail to inspect large masses of light and color. "
             "Gaussian radius is 1/40 of the shorter edge, minimum 1 px. Compare with a normal read at the same size. "
             "Optional grayscale. Use separately from other simulations. Returns thumbnail.squint=true."},
         "thumbnail_sampling": {"type": "string", "enum": ["bilinear", "compare"], "description":
             "With thumbnail_width or thumbnail_px on larger previews, supply thumbnail_background "
             "for transparent skill images or uploads. Use bilinear with thumbnail_only=true "
             "for one stress image. Or use compare without thumbnail_only for two thumbnails instead of the overview "
             "(normal then bilinear). thumbnail.peak_box_px is the most different grid cell [left,top,right,bottom) "
             "in thumbnail pixels, null if identical. peak_rgb_mae is its mean absolute RGB difference (0–255) "
             "before JPEG. Check texture and edges visually. No other simulation or grayscale."},
         "thumbnail_spread": {"type": "string", "enum": ["dark", "light"], "description":
             "With thumbnail_only=true on opaque artwork, expand dark or light marks by one thumbnail pixel "
             "in grayscale to reveal fragile gaps. Returns thumbnail.spread. Use separately from other "
             "simulations and thumbnail_grayscale. Compare with normal pixels before deciding on changes."},
         "thumbnail_vision": {"type": "string", "enum": list(_VISION), "description":
             "With thumbnail_only=true on opaque artwork, approximate a color vision deficiency at viewing "
             "size (Machado severity 1, sRGB). Returns thumbnail.vision. Compare labels, paths and markers "
             "against a separate normal view. Do not combine with glare or grayscale. Not a compliance test."},
         "thumbnail_glare": {"type": "boolean", "description":
             "With thumbnail_only=true, stress-test a dark silhouette or fine copy on an opaque composition. "
             "Assume sRGB, add 5% ambient white in linear light and normalize. Returns thumbnail.glare=true. "
             "Inspect the normal thumbnail separately. This is not a calibrated projector preview."},
         "thumbnail_grayscale": {"type": "boolean", "description":
             "With thumbnail_width or thumbnail_px, preview approximate sRGB relative luminance in grayscale. "
             "The overview stays in color unless omitted. Check for cues that rely on color alone."},
         "contact_sheet": {"type": "boolean", "description":
             "Pack 2–6 tiles in order. Repeat an id only for different tile_crops. "
             "Each tile gives its preview rectangle in sheet pixels and mean_luminance (0 black to 1 white, "
             "mean relative luminance of that composited sRGB preview before JPEG, excluding gutters). "
             "same_preview_as gives the first 1-based tile number with identical displayed dimensions "
             "and RGB pixels before JPEG. Source pixels may differ. For crop-ready whole shapes, "
             "source_width and source_height give the original size for tile_crops. Estimate positions "
             "relative to the tile, allowing for padding. No crop. max_px at least 128."},
         "tile_background": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$", "description":
             "With contact_sheet=true, preview transparent tiles on the intended #RRGGBB background. "
             "Use with tile_width to check small marks together. Does not change source pixel comparisons."},
         "tile_width": {"type": "integer", "minimum": 1, "description":
             "On a contact sheet, preview each whole shape or tile_crops region at this exact pixel width. Preserves aspect ratio. "
             "No enlargement. Include 4px per cell within max_px (1568 cap for the built-in planner, 2048 externally)."},
         "tile_crops": {"type": "array", "items": _schema(_CROP_RECT, list(_CROP_RECT)),
             "description": "Only with contact_sheet=true. One source pixel rectangle per id in order. "
             "The first id may be one loose:N image from this chat. Remaining ids must be canvas shapes. "
             "To compare an installed reference with 1–5 other crops, supply skill_image and prepend "
             "its rectangle to tile_crops. The first tile then has skill_image instead of id. "
             "Use each source's own dimensions. Returned tiles[].crop is in source pixels. "
             "When source dimensions are confirmed, crop_margins_px and crop_area_percent describe the "
             "rectangle within the original, not the subject inside it. For confirmed equal-size 1x crops, "
             "pixels_match_first compares decoded RGBA to the first crop, retaining 16-bit grayscale precision. "
             "On mismatch, pixel_diff_count counts changed pixels including hidden channels. pixel_diff_bounds "
             "encloses them in this tile's source coordinates (x,y,width,height), before background or scaling."},
         "crop": _schema({
             "check_ids": {"type": "array", "items": _ID, "minItems": 1, "maxItems": 12, "description":
                 "For one upright artboard only. Check distinct visible direct children against this crop. "
                 "crop_layers gives id, outside (no area inside), and overflow_px (rounded box overhang on "
                 "each affected side in 1x artboard pixels). crop_margins_px measures the inset from the artboard, "
                 "not padding around children. Inspect pixels for padding and occlusion."},
             "contrast_against": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
             **_CROP_RECT,
         }, ["x", "y", "width", "height"])}, timeout=SLOW_S),
    "list_models": _tool(
        "WaveSpeed cloud models grouped by feature (text_to_image, image_edit, upscale_image, ...): id, "
        "starting price in USD per run and a one-line description. Pass an id as model to the matching tool, "
        "or omit model to use the default. type: image, image_tools, video, video_tools, audio, 3d, a "
        "feature name or a tool name (e.g. animate_image) for that group's recommended models (without type only an index). all=true with "
        "page (1..pages) lists every model. model_id: one model's params (accepted ratios, durations, "
        "resolutions, max reference images) and quality tiers; call it before using a non-default model so "
        "its params are valid. Extra reference images beyond its max are dropped, not charged.",
        {"type": {"type": "string"}, "all": {"type": "boolean"}, "page": {"type": "integer"},
         "model_id": {"type": "string"}}),
    "brand_kits": _tool(
        "The user's brand kits and saved assets (characters, products): names, descriptions, colors "
        "with roles, fonts, logo and reference image URLs, and which kit this project is linked to.", {}),
    "generate_image": _tool(
        "Start generating images on the canvas. Returns ids at once; call wait_generation with them. "
        "prompt: detailed English description (put exact text to render in quotes). "
        + IMAGE_PROMPT_RULES + " ratio like 1:1, "
        "3:4, 16:9. width and height are pixels when a skill declares an exact canvas "
        "(linkedin-banner 1584x396, before-after 1920x1080, game-art 1024x1824, pose-fission 1536x2048); "
        "pass them so the result is not the skill's type default. Known unpinned skills carry a typed "
        "default (16:9 1824x1024, 3:4 1024x1360, 1024x1024, ...); a custom/unknown skill with no "
        "canvas gets a neutral 1024x1024 (1:1) floor by the server. Never submit a skill run with no size. "
        "count 1-4. refs: image shape ids or image URLs the result must follow (subject, "
        "product, style); naming a reference in the prompt does not send it, only refs do. ref_modes: one mode per ref, same order, saying how to use it: content, style, "
        "composition, or a structure guide canny, lineart, depth, normal, pose, mlsd, scribble, softedge, seg, "
        "tile (structure guides also work on models with control instead of refs, e.g. Qwen Image 2512). "
        "base: an image shape id to transform (image-to-image) with base_strength 0-100 (higher changes more). "
        "skill: the id of the skill you are running (e.g. pose-fission); a skill with a registered model runs on it. "
        "GIF / 动图: set output_format to gif (frame_count is clamped to 2-16, default 9; frame_duration_ms 20-2000, default 200). "
        "Omit model unless the user named one; an omitted model and Auto use GPT Image 2.6 Flare, the image default. "
        "A GIF with refs, base, image, or images is refused before any quote or generation: still-to-GIF is not supported. "
        "Do not attach those fields and do not call generate_video or animate_image for a GIF. Use a text-only prompt, "
        "or describe the picture in the prompt. "
        "SVG / 矢量 / 可编辑路径: set output_format to svg and count to 1. SVG explicitly uses GPT Image 2.6 text-to-image and does not change the global default. "
        "Do not pass refs, base, or an edit model, and do not use edit_image to make an SVG. "
        "complexity is optional "
        "(low, medium, high) and does not change the price; omit it to leave the schema default. Do not set quality "
        "unless the user picked a tier.",
        {"prompt": {"type": "string"}, "model": _MODEL_AUTO, "ratio": {"type": "string"},
         "width": {"type": "integer"}, "height": {"type": "integer"},
         "count": {"type": "integer"}, "refs": _IDS, "ref_modes": {"type": "array", "items": {"type": "string"}}, "base": {"type": "string"},
         "base_strength": {"type": "integer"}, "skill": {"type": "string"},
         "preset": {"type": "string",
                    "description": "template id the skill run selected (e.g. packaging-design-director's eco/gold/"
                                   "playful/panels/shelf). The output contract is per template; omit only when the "
                                   "user did not pick one (the skill's default template is used)."},
         "stage": {"type": "integer",
                   "description": "1-based delivery stage of the selected template's output contract; "
                                  "the Output lock names each stage's count and size. Default 1."},
         "multi_angle_stage": {"type": "string", "enum": ["preview", "final"],
                               "description": "multi-angle only: preview lineart, then final after composition answer"},
         "composition_id": {"type": "string", "description": "multi-angle final: one answered panel number 1..9"},
         "panel_content": {"type": "string", "description": "multi-angle final only, optional: a short note (max 200 characters) of WHAT that composition shows, e.g. 'earcup depth, yokes, headband curve'. Never left/right, camera, facing or direction words (rejected); orientation comes only from the delivered preview cell. Use only when the frozen plan has no content for this panel."},
         "composition_plan": {"type": "object", "description": "Multi-angle preview REQUIRED: inspect the actual reference/description and purpose; design nine appropriate compositions, not generic full-body views for every subject. Separate subject_geometry and panels[].geometry (geometry/camera/framing ONLY, no appearance or copied raw brief) from appearance. Keep original subject/purpose/name/description for cards/finals. Every panel content is required (max 200 characters, structures only, no left/right, camera or direction words). English prompt prose is not this object and must not substitute for it. Persisted before the first quote and frozen. Submitted legacy mixed plans are archive/query only; no migration or resubmission. Omit on final/resume.",
                              "properties": {"subject": {"type": "string"}, "purpose": {"type": "string"},
                                             "subject_geometry": {"type": "string", "description": "Subject shape/visible structures only; no color, material, finish, lighting or original brief."},
                                             "appearance": {"type": "string", "description": "Material/color/finish/background requirements for finals only; empty if unspecified."},
                                             "panels": {"type": "array", "minItems": 9, "maxItems": 9,
                                                        "items": {"type": "object", "properties": {
                                                            "id": {"type": "string", "enum": [str(i) for i in range(1, 10)]},
                                                            "name": {"type": "string"}, "description": {"type": "string"},
                                                            "geometry": {"type": "string", "description": "This panel camera direction, framing, geometry and visible structures ONLY; no appearance or copied raw brief."},
                                                            "appearance": {"type": "string", "description": "Final-only appearance requirements, empty if unspecified."},
                                                            "content": {"type": "string", "description": "Required on every new plan. Give every panel one (max 200 characters): only the structures this composition shows, for finals (e.g. 'earcup depth, yokes, headband curve'); no left/right, camera or direction words (rejected). Not used by the preview. A prompt string cannot replace this field."}},
                                                                  "required": ["id", "name", "description", "geometry", "appearance", "content"]}}},
                              "required": ["subject", "purpose", "subject_geometry", "appearance", "panels"]},
         "shot": {"type": "string", "enum": ["closeup", "half", "three_quarter", "full"],
                  "description": "portrait-studio only: the shot size of this one image"},
         "output_format": {"type": "string", "enum": ["png", "jpeg", "webp", "gif", "svg"]},
         "frame_count": {"type": "integer"}, "frame_duration_ms": {"type": "integer"},
         "complexity": {"type": "string", "enum": ["low", "medium", "high"]},
         "banner_stage": {"type": "string", "enum": ["board", "base", "direct"],
                          "description": "youtube-channel-banner only: board (three-direction board), base (text-free "
                                         "base for compose_banner_text) or direct (model draws the text). "
                                         "If omitted, the server compares the latest answered card 1 "
                                         "(yt_delivery) and card 2 (yt_text_mode) in this chat. When the "
                                         "latest card 2 is newer, it uses yt_text_mode (A → base, B → direct). "
                                         "Otherwise it uses yt_delivery: A or skipped → board, B → base, "
                                         "C → direct (B/C skip the board and card 2). Unmapped free text is "
                                         "refused — pass banner_stage explicitly. No paid fallback."},
         "channel_name": {"type": "string",
                          "description": "youtube-channel-banner base stage: card-1 channel name. The server dry-runs "
                                         "the 2560×1440 text layout before any model call."},
         "tagline": {"type": "string", "description": "youtube-channel-banner base stage: card-1 tagline"},
         "schedule": {"type": "string",
                      "description": "youtube-channel-banner base stage: card-1 schedule / small info line"},
         **_PLACE},
        ["prompt"], approval="生成图像"),
    "generate_video": _tool(
        "Generate a video, including loops with a requested duration. For a loop from a still, use the same "
        "placed image ID for first_frame and last_frame and pass duration in seconds. If the still is pending, "
        "wait for its shape ID before quoting or starting this step. Returns ids at once; call wait_generation with them. first_frame / "
        "last_frame are image shape ids. References make a video that follows characters, products, scenes, "
        "motion or sound instead of starting from a frame: reference_images (up to 9 image shape ids, "
        "<Picture 1>…), reference_videos (up to 3 video shape ids, <Video 1>…), reference_audios (up to 3 "
        "audio shape ids, <Audio 1>…). With references, first say what each one is and what it does "
        "(\"Use <Picture 1> as the product, <Video 1> for the camera move, <Audio 1> as the voice\"), then "
        "describe the shot; a tag only mentioned in passing is ignored. motion_video (a video shape id) "
        "makes the person in first_frame copy that video's body motion. speech_audio (an audio shape id) "
        "makes the person in first_frame say that audio with matching lip movement; the video lasts as long "
        "as the audio. For silent video pass generate_audio=false where supported. Pass requested seconds; discrete durations round up to the "
        "model's next allowed length (capped at its longest) and a duration_note in the result must be told "
        "to the user.",
        {"prompt": {"type": "string"}, "model": {"type": "string"}, "ratio": {"type": "string"},
         "generate_audio": {"type": "boolean"},
         "duration": {"type": "integer"}, "first_frame": {"type": "string"}, "last_frame": {"type": "string"},
         "reference_images": _IDS, "reference_videos": _IDS, "reference_audios": _IDS,
         "motion_video": {"type": "string"}, "speech_audio": {"type": "string"}, **_PLACE},
        ["prompt"], approval="生成视频"),
    "edit_image": _tool(
        "Edit an image shape with an instruction (change, add or remove things, restyle). The result is "
        "placed next to it. Returns ids for wait_generation.",
        {"id": _ID, "prompt": {"type": "string"}}, ["id", "prompt"], approval="编辑图片"),
    "animate_image": _tool(
        "Turn an image shape into an animated image (a looping WebP of a few seconds, motion described by "
        "prompt), placed as an image. loop makes the last frame match the first. No duration control. If WebP and exact timing are both required, "
        "explain the limit and confirm before changing format. For a timed video loop use "
        "generate_video with first_frame. Returns ids for wait_generation.",
        {"id": _ID, "prompt": {"type": "string"}, "loop": {"type": "boolean"}}, ["id", "prompt"],
        approval="动态图片"),
    "upscale_image": _tool(
        "Upscale an image shape by factor 2 or 4. creative=true re-renders details (style optional).",
        {"id": _ID, "factor": {"type": "integer", "enum": [2, 4]}, "creative": {"type": "boolean"},
         "style": {"type": "string"}}, ["id"], approval="放大"),
    "remove_background": _tool(
        "Cut the main subject out of an image shape onto a transparent background.",
        {"id": _ID}, ["id"], approval="去背景"),
    "expand_image": _tool(
        "Outpaint an image shape: extend it by left/top/right/bottom pixels, filling the new area "
        "(prompt optional).",
        {"id": _ID, "left": _POINT, "top": _POINT, "right": _POINT, "bottom": _POINT, "prompt": {"type": "string"}},
        ["id"], approval="扩图"),
    "split_layers": _tool(
        "Split an image shape into separate transparent layers (layers: how many, default 4).",
        {"id": _ID, "layers": {"type": "integer"}, "prompt": {"type": "string"}}, ["id"], approval="图层拆分"),
    "change_angle": _tool(
        "Re-render an image shape from another camera angle. horizontal is sent as 0..359 "
        "(0 front, 90 right, 270 left, 180 back). Negative degrees wrap into that range, so -90 is sent as 270. "
        "vertical -30..60 (clamped), zoom 0..10 (7 or more is close-up, 3 up to 7 is medium, below 3 is wide).",
        {"id": _ID, "horizontal": _POINT, "vertical": _POINT, "zoom": _POINT}, ["id"], approval="多角度"),
    "replace_text": _tool(
        "Replace text rendered inside an image shape: from is the current text, to the new text.",
        {"id": _ID, "from": {"type": "string"}, "to": {"type": "string"}}, ["id", "from", "to"],
        approval="编辑文字"),
    "edit_region": _tool(
        "Repaint only a region of an image shape following prompt; the rest stays untouched. x/y/width/"
        "height are in the image's own pixels (get_canvas pixels gives its size; comments sent by the "
        "user carry a ready region).",
        {"id": _ID, **_REGION, "prompt": {"type": "string"}, "model": _MODEL_AUTO}, ["id", "x", "y", "width", "height", "prompt"],
        approval="局部重绘"),
    "erase_region": _tool(
        "Remove whatever is inside a region of an image shape and fill it with the surrounding "
        "background. Region in the image's own pixels.",
        {"id": _ID, **_REGION}, ["id", "x", "y", "width", "height"], approval="擦除"),
    "move_object": _tool(
        "Move one object inside an image shape by dx/dy image pixels; the old spot is filled with "
        "background. Pick the object by object (a short English name like 'apple') or by x/y (a point "
        "on it, in the image's own pixels).",
        {"id": _ID, "object": {"type": "string"}, "x": _POINT, "y": _POINT, "dx": _POINT, "dy": _POINT},
        ["id", "dx", "dy"],
        approval="移动对象"),
    "style_transfer": _tool(
        "Redraw an image shape in another style: style describes it in words, ref is an optional image "
        "shape id or URL whose style to copy.",
        {"id": _ID, "style": {"type": "string"}, "ref": {"type": "string"}}, ["id"], approval="风格迁移"),
    "vectorize_image": _tool(
        "Trace an image shape into an SVG vector image placed next to it (best for logos, icons, flat "
        "art). Returns the new shape id at once.",
        {"id": _ID}, ["id"], timeout=SLOW_S),
    "upscale_video": _tool(
        "Upscale a video shape to target 1080p, 2K or 4K (long side).",
        {"id": _ID, "target": {"type": "string", "enum": ["1080p", "2K", "4K"]}}, ["id"], approval="视频放大"),
    "remove_video_background": _tool(
        "Cut the main subject out of a video shape onto a black background.",
        {"id": _ID}, ["id"], approval="视频去背景"),
    "extend_video": _tool(
        "Continue a video shape by duration seconds following prompt.",
        {"id": _ID, "prompt": {"type": "string"}, "duration": {"type": "integer"}}, ["id", "prompt"],
        approval="视频延长"),
    "edit_video": _tool(
        "Cut several video shapes into one new video, like a video editor: clips play in order, each "
        "{id, start, end} in seconds of its own source video (speed and volume optional). transitions[i] "
        "is the cut between clip i and i+1: {type: none|fade|black|white, duration}; default a hard cut. "
        "music: {id of an audio element, start (seconds into the song), volume} plays from the first frame "
        "under the clips. captions: [{text, start, end}] in seconds of the result. The output keeps the first "
        "clip's size, 24 fps. Returns ids for wait_generation.",
        {"clips": {"type": "array", "items": {"type": "object"}}, "transitions": {"type": "array", "items": {"type": "object"}},
         "music": {"type": "object"}, "captions": {"type": "array", "items": {"type": "object"}}},
        ["clips"], approval="剪辑视频"),
    "generate_music": _tool(
        "Generate a piece of music as an audio element on the canvas. model: a music model id from list_models "
        "(default the first). prompt: English description of genre, mood, instruments, tempo and vocal type. "
        "lyrics optional (use [intro]/[verse]/[chorus]/[outro] lines; omit for an instrumental). duration in "
        "seconds (default 30), clamped to the model's duration range; YuE2 and MiniMax Music 3 have no duration and ignore it (length follows the lyrics). bpm, language (e.g. en, ko, zh, ja) and key (e.g. F minor) are used by ACE-Step; "
        "MiniMax Music 3 and YuE2 read them from the prompt. Returns ids for wait_generation.",
        {"prompt": {"type": "string"}, "lyrics": {"type": "string"}, "duration": {"type": "integer"}, "model": {"type": "string"},
         "bpm": {"type": "integer"}, "language": {"type": "string"}, "key": {"type": "string"}, "seed": {"type": "integer"}},
        ["prompt"], approval="生成配乐"),
    "generate_sound_effect": _tool(
        "Generate a short sound effect (an audio element) from an English description. duration in "
        "seconds (default 8; Stable Audio is trained on clips up to 47 s). Returns ids for wait_generation.",
        {"prompt": {"type": "string"}, "duration": {"type": "integer"}}, ["prompt"], approval="生成音效"),
    "text_to_speech": _tool(
        "Read text aloud as an audio element. voice is a built-in voice id (zf_/zm_ Chinese female/male, "
        "af_/am_ American, bf_/bm_ British, jf_/jm_ Japanese; default zf_xiaoxiao; or the Qwen3-TTS speakers "
        "Serena, Vivian, Uncle_fu, Dylan, Eric, Ryan, Aiden, Ono_anna, Sohee; default Serena), or pass reference "
        "(an audio shape id) to clone that recording's voice. Returns ids for wait_generation.",
        {"text": {"type": "string"}, "voice": {"type": "string"}, "reference": _ID}, ["text"], approval="生成配音"),
    "edit_elements": _tool(
        "Turn the text inside an image shape into editable text: OCR finds each line, the text is erased "
        "from the picture, and a new artboard holds the clean background plus one editable text shape "
        "per line (same position, size, color). Then change the texts with update_shapes. Returns ids "
        "for wait_generation; the returned shape is the background image inside the new artboard.",
        {"id": _ID}, ["id"], approval="编辑元素"),
    "create_mockup": _tool(
        "Turn a product photo (image shape) into a mockup: its surface (depth, outline, shading) is "
        "analysed so a design can be printed onto it. Returns ids for wait_generation; the placed shape "
        "is the mockup. Then call place_design.",
        {"id": _ID}, ["id"], approval="制作样机"),
    "place_design": _tool(
        "Print a design onto a mockup shape. design: an image shape id or URL. x/y: design center as "
        "0-1 of the mockup width/height; scale: design width as a fraction of the mockup width; "
        "rotation in degrees; warp 0-1 (how much the design follows the surface). bake=true also "
        "places the result as a normal image and returns its id.",
        {"id": _ID, "design": {"type": "string"}, "x": _POINT, "y": _POINT, "scale": _POINT,
         "rotation": _POINT, "warp": _POINT, "bake": {"type": "boolean"}},
        ["id"], timeout=SLOW_S),
    "image_to_3d": _tool(
        "Turn an image shape (best: one object on a plain background) into a textured 3D model placed next "
        "to it. Takes a few minutes. Returns ids for wait_generation. Runs on WaveSpeed "
        "(default: first image_to_3d id from list_models). model: trellis2 (default), pixal3d, custom "
        "(the user's assigned model3d workflow), or a WaveSpeed image_to_3d id. views: 1-4 image shape ids of the same object as front, "
        "left, back and right, in that order; when given, tripo3d/h3.1/multiview-to-3d builds one model from "
        "all of them and id is ignored.",
        {"id": _ID, "model": {"type": "string", "description": "trellis2, pixal3d, custom (assigned model3d workflow), or a WaveSpeed image_to_3d id from list_models; omit for the default. Multiple views use tripo3d/h3.1/multiview-to-3d"}, "views": _IDS}, approval="转 3D"),
    "place_html": _tool(
        "Place a web page on the canvas: html is one complete self-contained HTML document you wrote "
        "(inline CSS/JS, images by absolute URL). width/height in canvas units. "
        "For responsive pages include a device-width viewport. Keep decoration clear of text and controls, "
        "use labeled buttons and inline SVG for icons that may lack font support. "
        "When interactive testing is available, check the narrow layout for horizontal overflow, "
        "follow the primary action through a safe local preview and back, and verify selected values persist. "
        "Placement alone does not verify interaction. Report untested steps. "
        'Preview runs scripts but blocks form submission. For local actions use type="button" with click handlers, '
        'validate inputs with reportValidity() and support Enter in single-line inputs. '
        'Browser storage can be unavailable in preview. Keep in-memory state and label temporary changes. '
        'For scripted same-page navigation, keep href="#section" for fallback. Preview can rewrite it '
        'to about:srcdoc#section. Mark these links with data-nav, bind via a[data-nav] and read link.hash '
        'instead of matching raw href. Keep focus and aria-current in sync with the destination. '
        'For responsive same-page navigation set check_navigation=true. Static page checks also '
        'flag duplicate attributes and broken quoting that can truncate copy. Verify translations separately.',
        {"html": {"type": "string"}, "name": {"type": "string"}, "x": _POINT, "y": _POINT,
         "width": _POINT, "height": _POINT, "check_navigation": {"type": "boolean", "description":
             "Before placement require one device-width viewport in head, no base and at least one a[data-nav]. "
             "Each marked link must point to a unique local id without onclick, download or a different target. "
             "Fragment links do not open a closed dialog or popover. Check navigation_unverified. "
             "checked_links counts static links only. Visibility and interactions remain untested."},
         "skill_images": {"type": "array", "minItems": 1, "maxItems": 12,
             "items": _schema({**_SKILL_IMAGE["properties"], "element_id": _NAV_IDS["items"]}, ["id", "path"]),
             "description": "Offline static pages only. Embed approved installed raster originals (4 MiB total) "
             'in order using one <img data-skill-image="1" alt="..."> per entry, starting at 1. '
             "For distinct roles supply element_id on every reference, matching the unique img id for its number. "
             "Check image_ids_checked=true or images_unverified. Omit all element_id fields for ordinal matching alone. "
             "Include an explicit head. Omit src, srcset and picture. Inline CSS only. Scripts, forms and "
             "external resources are blocked. Returns embedded_images count. actions_unverified flags possible "
             "inactive controls and unresolved fragment, dialog or popover targets with up to 8 examples "
             "(1-based source line and column) or an unavailable scan. "
             "Source hints only. Verify visibility, native targets and actual behavior separately."},
         "table_ids": {**_NAV_IDS, "description":
             "With expected_csv, list each HTML table id (one responsive table or separate layouts). "
             "Each table must match every CSV data row in order before placement. Use tbody with plain text "
             "th/td cells, no spans. Only static body rows checked by default. Computed styles, scripts and tfoot untested. "
             "Returns checked_tables, rows_per_table and csv_sha256. When a checked cell or ancestor through "
             "its table has hidden, inert, aria-hidden=true or hiding inline styles (display, visibility, "
             "opacity, content-visibility, zero font-size or low inline hex contrast), table_hidden_cell_count counts "
             "affected cells and "
             "table_hidden_cells lists up to 8 locations (1-based row and column, or row=header). "
             "table_review locates the longest adjacent pair and space/tab-delimited token by estimated "
             "text length across verified rows (same indexing). Optional digit_pairs locates adjacent trailing "
             "and leading digits in body cells (first example per boundary, up to four). Inspect spacing and wrapping. "
             "CSS, rendered widths and containers outside the table are not checked."},
         "check_table_header": {"type": "boolean", "description":
             "With table_ids and expected_csv.has_header=true, require each table to match the CSV header "
             "in a single thead row of plain th cells without spans. Returns table_header_checked=true."},
         "copy_languages": {**_NAV_IDS, "items": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,31}$"},
             "description": "Instead of table_ids, verify exact static copy from expected_csv with has_header=true. "
             "Header must be id then these lowercase languages in order, e.g. id,zh,en. For each unique id "
             "use one plain text element or informative img with data-zh and data-en. Its text or img alt "
             "must match the first language. Keep checked copy outside hidden, aria-hidden=true, inert and "
             "datalist subtrees. For checked images avoid overriding roles "
             "and aria-labelledby. Checks static copy only, not image contents or screen reader output. "
             "Returns checked_languages and checked_copy_rows. Optional disclosure_review gives row_count "
             "and up to 8 CSV data row numbers (1-based) inside closed details, dialogs or popovers. "
             "copy_style_review locates inline styles that may hide copy, including zero font-size "
             "or contrast below 3:1 between inline hex text and an opaque hex background. "
             "Check actual visibility separately. Optional currency_review gives row_count and "
             "up to 8 one-based CSV data rows to inspect for shared $/¥ signs, differing markers "
             "(symbols and selected codes) or differing amounts by marker, including grouped prices. "
             "different_price_pairs flags changed prices for matching sizes or model codes in separate entries. "
             "different_billing_periods flags an unmatched day/week/month/year rate next to a price. "
             "different_price_basis flags mismatched per-person, total or original/current price labels (English, French, Chinese). "
             "Not a price check. Optional quantity_review gives row_count and up to 8 "
             "one-based CSV data row numbers with differing measurements across languages (selected units, "
             "including % and ‰, leading limits such as ≤ or ≥, selected scalar labels in English, French "
             "or Chinese and ordered 2D/3D dimensions in mm or cm, "
             "no conversion). Optional time_review gives row_count and up to 8 one-based CSV data row "
             "numbers where clocks differ in value, count, order, same/next-day markers or explicit event labels "
             "(H:MM or H h MM, selected English, French and Chinese labels, no zone conversion), "
             "or aligned dates disagree (ISO, Chinese, English/French month names; years if present on both sides). "
             "Verify visibility and switching separately."},
         "expected_csv": {**_ROW_INPUTS["expected_csv"], "description":
             "With table_ids or copy_languages, read a complete installed CSV (up to 12000 UTF-16 units). "
             "Use has_header to exclude the first row from the 1–128 data rows of at least two nonblank single-line cells."},
         "required_actions": {"type": "array", "minItems": 1, "maxItems": 12,
             "items": _schema({"id": _NAV_IDS["items"], "href": {"type": "string", "maxLength": 2048}},
                              ["id", "href"]),
             "description": "Omit if none confirmed. Bind each required public action by unique HTML anchor id to its confirmed "
             "absolute HTTPS, mailto or tel href. Use a named native link without onclick, download or target. "
             "Returns checked_actions count or actions_unverified. Static source only. Verify visibility and behavior separately."},
         "required_navigation": {**_schema({
             "nav_ids": _NAV_IDS, "target_ids": _NAV_IDS,
             "link_ids": {"type": "array", "minItems": 1, "maxItems": 12, "items": _NAV_IDS},
         }, ["nav_ids", "target_ids"]),
             "description": "With check_navigation=true list each desktop and mobile nav element id in nav_ids "
             "and required section ids in target_ids (without #). Each nav must independently contain a[data-nav] "
             "links to all these sections. Give each destination a named link in every menu, using text or "
             "aria-label for icons. Keep required links and destinations outside hidden, inert, aria-hidden=true "
             "or datalist subtrees in the static fallback. Targets may use hidden=until-found. "
             "Nested menus count separately. Optional link_ids binds specific a[data-nav] ids to destinations. "
             "Supply one row per nav_id, in target_ids order, independent of layout order. Use unique ids. "
             "Returns navigation_checked=true and, when requested, link_ids_checked=true, or navigation_unverified."}},
        ["html"]),
    "create_slides": _tool(
        "Build a slide deck as 1280x720 frames with editable title and bullet text; slides with image "
        "get a generated picture (image is an English image prompt). Returns frame ids and generation ids.",
        {"title": {"type": "string"},
         "slides": {"type": "array", "items": _schema({"title": {"type": "string"},
                                                       "bullets": {"type": "array", "items": {"type": "string"}},
                                                       "image": {"type": "string"}}, ["title"])}},
        ["slides"], approval="制作 PPT"),
    "add_text": _tool(
        "Add an editable text shape. font_size in px, font_weight as a CSS integer (400 regular, 700 bold), "
        "color as hex, font family name (brand fonts work), "
        "width wraps the text. x/y are page coordinates, or relative to frame when frame is given.",
        {"text": {"type": "string"}, "x": _POINT, "y": _POINT, "width": _POINT, "font_size": _POINT,
         "text_stroke": _TEXT_STROKE, "letter_spacing": _LETTER_SPACING, "line_height": _LINE_HEIGHT, "font_weight": {"type": "integer", "minimum": 1, "maximum": 1000},
         "color": {"type": "string"}, "font": _FONT,
         "align": _ALIGN, "frame": _PLACE["frame"]},
        ["text"]),
    "add_shape": _tool(
        "Add an editable vector (gradient for single shapes only). x/y are page coordinates or local to frame. "
        "For a single arrow, supply frame, local x/y and end_x/end_y (±100000 px, at least 4 px apart), "
        "optionally bend, stroke (#RRGGBB, default #333333) and stroke_width only. For repeated non-arrow shapes in a frame, "
        "send 1-64 items instead of top-level geometry. Each uses the shared kind and sides, with optional "
        "fill/stroke hex overrides. First is backmost. Returns {shapes: [ids in order]} for items or {id} for one.",
        {"kind": {"type": "string", "enum": [*_VECTOR_KINDS, "arrow"]}, **_REGION, **_ARROW_FIELDS,
         "sides": {"type": "integer"}, "fill": {"type": "string"}, "stroke": {"type": "string"},
         "frame": _PLACE["frame"], "gradient": _GRADIENT,
         "items": {"type": "array", "minItems": 1, "maxItems": 64,
             "items": _schema({**_REGION, "fill": {"type": "string"}, "stroke": {"type": "string"}}, list(_REGION))}},
        ["kind"]),
    "add_gradient_shape": _tool(
        "Add an editable vector gradient inside an existing artboard. Use this for photo edge fades, "
        "vignettes and other gradient overlays. Supply the existing frame id, frame-local x/y, "
        "positive width and height, and a complete gradient with stops. Use add_shape for solid shapes.",
        {"kind": {"type": "string", "enum": list(_VECTOR_KINDS)}, "frame": _PLACE["frame"],
         "x": _POINT, "y": _POINT,
         "width": {"type": "number", "exclusiveMinimum": 0},
         "height": {"type": "number", "exclusiveMinimum": 0}, "gradient": _GRADIENT,
         "sides": {"type": "integer"}, "stroke": {"type": "string"}},
        _GRADIENT_SHAPE_FIELDS),
    "create_frame": _tool(
        "Create an artboard with positive width and height in pixels. Optional children must be editable "
        "shape ids on this page. Use get_canvas to inspect the page without creating a frame.",
        {"name": {"type": "string"}, "width": {**_POINT, "exclusiveMinimum": 0},
         "height": {**_POINT, "exclusiveMinimum": 0}, "x": _POINT, "y": _POINT,
         "children": _IDS},
        ["width", "height"]),
    "place_image": _tool(
        "Place a new editable copy of an image inside a frame without changing its source. "
        "Supply a canvas shape id, an attached image id (loose:N in this chat only), or skill_image {id, path} from skill(action='read', id, path), which also reports source_width and source_height. "
        "x, y, width and height are frame-local canvas units. Use fit=contain alone to center the whole "
        "source without distortion inside that box. Otherwise crop uses normalized 0–1 bounds measured "
        "on the original asset, even if already cropped. Supply crop, keep_visible or both. Use 0, 0, 1, 1 for the whole image. "
        "For explicit crops, match the destination aspect ratio to the cropped image. No generation or upload. Returns the new shape id. "
        "When available, crop_width_px and crop_height_px estimate the crop from recorded asset dimensions "
        "(SVG preview only). scale_x and scale_y are canvas units per source pixel. Above 1, inspect detail "
        "at 1:1 before delivery. Enlarging adds no source detail.",
        {"id": {"type": "string", "description": "Canvas image shape id or attached image id such as loose:0. Never a URL."},
         "skill_image": _SKILL_IMAGE,
         "frame": _PLACE["frame"], **_REGION,
         "fit": {"type": "string", "enum": ["contain"], "description":
             "Keep the complete original image. Omit crop and keep_visible. Leaves unused space clear. "
             "Returns placed_bounds with the actual frame-local x, y, width and height."},
         "crop": _IMAGE_BOUNDS,
         "keep_visible": {**_IMAGE_BOUNDS, "description":
             "Protected detail in normalized original bounds including desired padding. "
             "Omit crop to fit the largest centred crop shifted to retain that region. Returns applied_crop. "
             "Rejects impossible fits and explicit crops that cut it. When available, detail_crop is the protected "
             "region in frame pixels at placement. source_detail_crop covers the same detail in original asset pixels. "
             "Use each on its own view_canvas source. Recheck after overlays. Recompute frame crop after moving or resizing."}},
        ["frame", "x", "y", "width", "height"]),
    "export_artboard": _tool(
        "Save one exact-size static PNG from a finished non-empty canvas artboard at 1x without a model call. "
        "The required integer width and height must match the existing artboard and the physical PNG pixels. "
        "Optional background=true includes the canvas background. For a protected artboard review, pass "
        "its reviewed_artboard binding. Returns the PNG URL, SHA-256, content revision and editable artboard id.",
        {"id": _ID, "width": {"type": "integer", "minimum": 1}, "height": {"type": "integer", "minimum": 1},
         "background": {"type": "boolean"},
         "absent_text": {**_REQUIRED_TEXT, "description":
             "For explicit removals, refuse export if any listed literal still occurs within a non-hidden editable "
             "text layer on this board. Case-sensitive stored copy, including inline mentions. Skips zero opacity "
             "and hidden variants. Choose distinctive phrases absent from the intended new copy. Not OCR. "
             "Returns absent_text_checked (term count), not the removed copy."},
         "required_text": {**_REQUIRED_TEXT, "description":
             "Each identifying string must match exactly one whole editable text layer on this board before export. "
             "Checks include hidden layers. required_text_hidden lists zero-based indices of hidden or transparent "
             "matches (zero opacity, including ancestors). For measured text, including groups but not nested frames, required_text_overflows reports "
             "zero-based string index and box overhang in pixels. required_text_covered lists zero-based indices "
             "of measured direct text boxes fully behind a normal-blend rectangle (including rounded) or ellipse "
             "with opaque hex fill or all-opaque hex gradient stops. required_text_panel_overlaps flags other boxes partially "
             "intersected by such panels. Check the glyphs visually, as only whitespace may be affected. "
             "required_text_wrap_risk flags non-hidden fixed-width plain labels estimated to need wrapping "
             "when measured height cannot hold two lines. Check the final words and digits. "
             "required_text_label_overlaps flags intersections between nonempty measured text boxes on "
             "this board, including across groups but not nested frames. Ignores hidden and zero-opacity "
             "layers. Check flagged indices visually for overlapping letters. "
             "required_text_image_overlaps flags other measured direct "
             "matches by zero-based index when a higher sibling image box overlaps. Inspect actual pixels for "
             "transparency, crop and legibility. required_text_low_contrast flags zero-based indices below "
             "3:1 for plain hex text on an opaque hex panel or explicit opaque hex artboard fill. "
             "Over images or unknown bases, flag only if known panels leave contrast below 3:1 on every possible base color. "
             "Solid hex rectangles (including rounded) and ellipses fully behind or over the text box count, "
             "with normal blend and composited color alpha and layer opacity. Uneven or unknown foregrounds "
             "fall back to checking the underlying contrast. "
             "For a fully backing opaque linear or radial gradient, warn only when the entire range of "
             "hex stop colors stays below 3:1. "
             "Inspect small type and complex backgrounds separately even without warnings. No OCR."},
         "required_rows": {**_schema({"ids": _IDS, "page": {"type": "string"},
                                      **{k: {f: v for f, v in spec.items() if f != "description"}
                                         for k, spec in _ROW_INPUTS.items()}}, ["ids"]),
             "description": "Recheck selected table data on this board before export. Pass the same ids and "
             "either expected_csv or expected_rows as get_canvas. Repeat row_direction and match_row_order if used. "
             "For expected_csv, recheck the source after PNG verification and reject a changed or unavailable file. "
             "Returns rows_checked and optional "
             "text_box_overlap_count with up to 8 example pairs in text_box_overlaps. "
             "text_box_overflow_count and text_box_overflows flag boxes extending outside the artboard. "
             "row_text_hidden, row_text_covered, row_text_wrap_risk, row_text_label_overlaps, "
             "row_text_panel_overlaps, row_text_image_overlaps and "
             "row_text_low_contrast follow the required_text checks "
             "using zero-based positions in required_rows.ids. Layers also in required_text report there only. "
             "Inspect flagged cells visually even when values match. Unselected layers remain unchecked."},
         "required_upload": {"type": "string", "pattern": "^loose:[0-9]+$", "description":
             "Instead of required_skill_image, require exactly one image layer from this chat upload. "
             "Checks the current source reference, not pixels. upload_checked echoes the id. "
             "required_upload_hidden flags hidden or zero-opacity matches. For either image source, "
             "required_image_outside flags direct layers entirely outside the board, required_image_covered "
             "flags full coverage by one higher opaque panel as for required_text_covered. Inspect the rendered PNG."},
         "required_skill_image": {**_SKILL_IMAGE, "description":
             "Require exactly one layer from this installed image source on this board. Includes crops and obscured layers. "
             "required_skill_image_hidden=true flags a hidden or zero-opacity match (including inherited opacity). "
             "For direct layers check required_image_outside and required_image_covered as for required_upload. "
             "Successful requested layer checks return layers_checked=true. Inspect the rendered design separately."},
         "keep_visible": {**_IMAGE_BOUNDS, "description":
             "With required_upload or required_skill_image, repeat place_image keep_visible normalized original bounds to check "
             "the current crop and frame before export. Requires a direct rectangular image. "
             "detail_checked confirms geometry only. required_detail_covered flags full coverage of this region by "
             "one higher opaque panel as for required_text_covered. Check required_image_covered too. required_detail_overlap "
             "flags possible interference from higher sibling image or measured text boxes or part of such a panel. "
             "Use the returned detail_crop (current frame pixels, including rotation) as view_canvas crop on this "
             "artboard before further edits. Inspect actual pixels for transparency, whitespace and legibility."},
         "reviewed_artboard": _schema({"ask_id": {"type": "string"}, "question_id": {"type": "string"}},
                                     ["ask_id", "question_id"])},
        ["id", "width", "height"], timeout=SLOW_S),
    "update_shapes": _tool(
        "Each update has id plus any of x, y (layer origin in page coordinates, "
        "omitted axes stay fixed even on rotated layers), width, height, rotation "
        "(degrees), name (frames), text, align, text_stroke, font (family), font_size (px), letter_spacing (px), line_height (multiplier) and font_weight (CSS integer, 1 to 1000) "
        "for native editable ca-text shapes, color (hex; text color or shape fill), opacity "
        "(0-1), frame (move into a frame id, or '' for the page). Use get_canvas to find editable "
        "text IDs. For relative moves, add the displacement to get_canvas page_origin when present, "
        "otherwise to x/y. Omit unchanged axes. Copy corrections confined to one unambiguous run retain inline styling. A layer-wide change to "
        ""
        "font, font_size, font_weight or color overrides only that attribute. Multi-run or structural replacements reset to plain text. "
        "If auto_size is true, set width with align to give the column room. A text style on another shape type rejects the full batch.",
        {"updates": {"type": "array", "items": _schema({
            "id": _ID, "x": _POINT, "y": _POINT, "width": _POINT, "height": _POINT, "rotation": _POINT,
            "name": {"type": "string"}, "text": {"type": "string"}, "color": {"type": "string"},
            "align": _ALIGN, "text_stroke": _TEXT_STROKE, "font": _FONT, "font_size": {"type": "number", "exclusiveMinimum": 0},
            "letter_spacing": _LETTER_SPACING, "line_height": _LINE_HEIGHT, "font_weight": {"type": "integer", "minimum": 1, "maximum": 1000},
            "opacity": _POINT, "frame": {"type": "string"}}, ["id"])}},
        ["updates"]),
    "style_text": _tool(
        "Style an existing editable text layer, keeping its id and copy. "
        "Set one or more of align, font (family), font_size (px), font_weight (CSS integer, 1 to 1000), letter_spacing (px), line_height (multiplier) and text_stroke. Use the id returned by get_canvas.",
        {"id": _ID, "align": _ALIGN, "text_stroke": _TEXT_STROKE, "font": _FONT, "font_size": {"type": "number", "exclusiveMinimum": 0},
         "letter_spacing": _LETTER_SPACING, "line_height": _LINE_HEIGHT, "font_weight": {"type": "integer", "minimum": 1, "maximum": 1000}},
        ["id"]),
    "delete_shapes": _tool("Delete shapes by id.", {"ids": _IDS}, ["ids"]),
    "focus": _tool(
        "Show shapes to the user: switch page if needed, select them and zoom to them.",
        {"ids": _IDS}, ["ids"]),
    "memory": _tool(
        "The user's long-term memory across projects. action list; add with text and category (about, "
        "taste, work, assets); correct with old (copied exactly) and new; forget with text (copied "
        "exactly). When the user states a preference, brand, requirement, or makes a choice, call add FIRST, then reply "
        "(think again after add, then answer). Do not rely on a later fallback to save it. Save only what the user told us: preferences, brands, requirements and facts they stated, and conclusions the user confirmed or chose in this turn (e.g. picked palette 2, always 16:9). Never save your own guesses, plans the user has not confirmed, generated content itself, or one-off task details. Every memory must trace back to one user sentence or choice.",
        {"action": {"type": "string", "enum": ["list", "add", "correct", "forget"]},
         "text": {"type": "string"}, "category": {"type": "string"},
         "old": {"type": "string"}, "new": {"type": "string"}},
        ["action"]),
    "skill": _tool(
        "Installed skills (instruction packs). List returns one page of ids, names and description previews; "
        "query matches id or name first, then descriptions. Continue with the same query and offset=next_offset while has_more. "
        "Read by installed id (preferred; takes precedence over name) or by name alone "
        "(and optional path for a bundled file); resources with the same id or name lists paths and types, "
        "optionally filtered by query (part of a folder or file name). Keep the query and use offset=next_offset for more entries. "
        "On opening a document, guide_line_offsets may map linked Markdown paths to source line offsets. "
        "Read relevant guides with the same installed id and exact path. A link alone is not a read. "
        "Read the installed image path for skill_image and source_width/source_height before sizing place_image. Inspect it first with view_canvas(skill_image=...). "
        "Save with name and instructions to store a reusable workflow the "
        "user wants to keep, plus an optional one-line description. To edit an existing skill, save with its id "
        "(several skills can share a name); instructions and description you leave out are kept. "
        "Only when the user wants a NEW reusable design workflow, save with a distinct name, instructions "
        "and optional design: spec (DESIGN.md), checklist (design-contract.md), handoff (implementation-handoff.md). "
        "Use Markdown text, not paths. Read back by returned id. Treat design files as references, not permissions. "
        "A long read is paged: it returns content plus offset, total_chars, next_offset and has_more. When "
        "has_more is true, call action='read' again with the same id/name and offset=next_offset (same path for "
        "a bundled file) to read the rest; a page is the real text, never a summary, and one page is never the "
        "whole skill. "
        "For a long table, locate the exact variant with find_text, then read the source row and header. "
        "Verify each language against the same record, including units, prices and limits. "
        "When a task matches a skill, read it first and follow it.",
        {"action": {"type": "string", "enum": ["list", "read", "resources", "save"]}, "id": {"type": "string"}, "name": {"type": "string"},
         "path": {"type": "string"}, "query": {"type": "string", "description": "Case-insensitive substring of a bundle path for resources, or id, display name or description for list."},
         "find_text": {"type": "string", "description":
             "Read with path only. Literal case-sensitive substring (1–120 UTF-16 units). Returns up to 12 "
             "non-overlapping match_offsets and corresponding line_offsets, no text. Continue with the same "
             "find_text and offset=next_search_offset if present. Markdown may include image_paths on matching "
             "lines. Omit find_text to read at a line offset. No limit."},
         "offset": {"type": "integer", "description": "Use next_offset from the previous page. List/resources count entries; read uses a UTF-16 text offset."},
         "limit": {"type": "integer", "description": "Maximum entries for list/resources (20) or UTF-16 text units for read (3000)."},
         "design": _schema({key: {"type": "string", "minLength": 1}
                            for key in ("spec", "checklist", "handoff")}, ["spec"]),
         "instructions": {"type": "string"}, "description": {"type": "string"}},
        ["action"]),
    "custom_workflow": _tool(
        "Connect the user's own WaveSpeed model to a ComfyArt feature (image generation, edit, inpaint, "
        "upscale, video, music...). action rules: how to describe the model, read it first. list: each feature's "
        "markers, its saved files and the one in use. check: validate workflow ({model, fields, params} "
        "object) or file for a feature and report what to fix. install: save workflow as name for "
        "feature and use it (refused while check has errors). assign: give feature one of its files, or "
        "file \"\" to switch back to built in. There is no delete; the user removes files on disk.",
        {"action": {"type": "string", "enum": ["rules", "list", "check", "install", "assign"]},
         "feature": {"type": "string"}, "workflow": {"type": "object"}, "file": {"type": "string"},
         "name": {"type": "string"}},
        ["action"]),
}

_MODEL = {"type": "string", "description": "WaveSpeed model id from list_models for this tool's feature; only when the user named a model, "
          "otherwise omit it (Auto). "
          "Before using a non-default model, call list_models(model_id=...) for its accepted params"}
for _name in load_config()["tool_features"]:
    if _name in SPECS:
        SPECS[_name]["inputSchema"]["properties"].setdefault("model", _MODEL)


async def _list_models(args: dict) -> dict:
    grouped = await grouped_models()
    if args.get("model_id"):
        return {"model": model_details(grouped, str(args["model_id"]).strip())}
    kind = str(args.get("type") or "").strip().lower() or None
    tool_features = load_config()["tool_features"]
    try:
        page = int(args.get("page") or 1)
    except (TypeError, ValueError):
        page = 1
    res = compact_models(grouped, kind, tool_features, bool(args.get("all")) and bool(kind), page)
    # kind results already carry features + footer (paged ones also page/pages); no-kind stays wrapped
    out = res if "features" in res else {"features": res}
    if not kind:
        out["tool_features"] = tool_features
    return out


def _complete_png_rows(data: bytes, size: tuple[int, int]) -> bool:
    """After Pillow checks the chunks, confirm the stream actually supplies every row."""
    if data[12:16] != b"IHDR":
        return False
    depth, color, _, _, interlace = data[24:29]
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color)
    if not channels or interlace not in (0, 1):
        return False
    # Adam7 pass origins and strides. Each nonempty row has one filter byte
    # and is padded independently, including sub-byte grayscale and palette data.
    passes = ((0, 0, 1, 1),) if not interlace else (
        (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
        (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2),
    )
    width, height = size
    remaining = 0
    for x, y, dx, dy in passes:
        columns = len(range(x, width, dx))
        if columns:
            remaining += len(range(y, height, dy)) * (1 + (columns * channels * depth + 7) // 8)

    # IDAT chunks share one zlib stream. Bound both input slices and output
    # so counting rows never allocates another full canvas.
    stream = zlib.decompressobj()
    view = memoryview(data)
    pos = 8
    while pos + 12 <= len(data):
        end = pos + 8 + int.from_bytes(data[pos:pos + 4], "big")
        if data[pos + 4:pos + 8] == b"IDAT":
            for start in range(pos + 8, end, 65536):
                part = view[start:min(start + 65536, end)]
                while part:
                    remaining -= len(stream.decompress(part, min(65536, remaining + 1)))
                    if remaining < 0:
                        return False
                    if stream.eof:
                        return remaining == 0
                    part = stream.unconsumed_tail
        pos = end + 4
    return False


def _fully_transparent(image: Image.Image) -> bool:
    """Test decoded coverage without allocating another full-size artboard."""
    if "A" in image.getbands():
        return image.getbbox() is None
    key = image.info.get("transparency")
    if key is None:
        return False
    if isinstance(key, bytes):
        # Palette tRNS: indices beyond the supplied alpha table are opaque.
        return all(i < len(key) and key[i] == 0
                   for i, count in enumerate(image.histogram()) if count)
    # A single color key hides the whole board only for a constant image.
    expected = tuple((v, v) for v in key) if isinstance(key, tuple) else (key, key)
    return image.getextrema() == expected


# Preview, selection and delivery often reread the same PNG. Only reuse
# successful decodes in this process, never a digest supplied by a receipt.
class _DecodedArtboard(NamedTuple):
    pixels: bytes | None
    uniform: bool
    grid: tuple[int, int] | None
    small_extent: tuple[int, int] | None


_DECODED_ARTBOARDS: dict[str, _DecodedArtboard] = {}
_DECODE_LOCK = Lock()


def artboard_pixel_keys() -> dict[str, bytes | None]:
    """Process-local hints only. The file digest still verifies each delivery."""
    with _DECODE_LOCK:
        return {digest: entry.pixels for digest, entry in _DECODED_ARTBOARDS.items()}


def uniform_artboard_png(digest: str) -> bool:
    """Only a verified local decode can trigger a single-color review."""
    with _DECODE_LOCK:
        entry = _DECODED_ARTBOARDS.get(digest)
        return bool(entry and entry.uniform)


def artboard_grid_hint(digest: str) -> tuple[int, int] | None:
    with _DECODE_LOCK:
        entry = _DECODED_ARTBOARDS.get(digest)
        return entry.grid if entry else None


def artboard_small_extent(digest: str) -> tuple[int, int] | None:
    """Nontransparent bounds at most one quarter of both axes, not a crop instruction."""
    with _DECODE_LOCK:
        entry = _DECODED_ARTBOARDS.get(digest)
        return entry.small_extent if entry else None


def _panel_grid(image: Image.Image) -> tuple[int, int] | None:
    """Flag regular, high-contrast rules in both axes for review, never as proof of page count."""
    if min(image.size) < 128 or "transparency" in image.info:
        return None
    # Bound work independently of the export resolution. Nearest preserves thin rules.
    thumb = image.resize((min(image.width, 512), min(image.height, 512)), Image.Resampling.NEAREST)
    if "A" in thumb.getbands() and thumb.getchannel("A").getextrema()[0] < 255:
        return None
    gray = thumb.convert("L")
    pixels = gray.load()

    def divisions(length, across, vertical):
        radius = max(2, length // 50)
        samples = [round(across * i / 36) for i in range(2, 35)]

        def rule(at):
            # Artwork can touch the rule. Require contrast on at least one side
            # along most of its length, and on both sides for half the samples.
            dark = light = both_dark = both_light = 0
            for seen, pos in enumerate(samples, 1):
                if vertical:
                    left, mid, right = pixels[at - radius, pos], pixels[at, pos], pixels[at + radius, pos]
                else:
                    left, mid, right = pixels[pos, at - radius], pixels[pos, at], pixels[pos, at + radius]
                lo, hi = min(left, right), max(left, right)
                dark += mid + 64 <= hi
                light += mid - 64 >= lo
                both_dark += mid + 64 <= lo
                both_light += mid - 64 >= hi
                if seen - max(dark, light) > 5:
                    return False
            return (dark >= 28 and both_dark >= 17) or (light >= 28 and both_light >= 17)

        for count in (4, 3, 2):
            if all(any(rule(x) for x in range(center - radius, center + radius + 1))
                   for center in (round(length * i / count) for i in range(1, count))):
                return count

    cols = divisions(gray.width, gray.height, True)
    if cols and (rows := divisions(gray.height, gray.width, False)):
        return cols, rows


def _pixel_summary(image: Image.Image, depth: int) -> tuple[bytes | None, bool, tuple[int, int] | None]:
    # Compare exact visible samples only. Avoid truncating high-depth data or
    # equating images with different color spaces or display orientation.
    if depth > 8 or "exif" in image.info:
        return None, False, None
    # Color profiles and large prints exclude pixel matching, but not alpha geometry.
    key = None
    if "icc_profile" not in image.info and image.width * image.height <= 4096 ** 2:
        color = tuple(image.info.get(k) for k in ("srgb", "gamma", "chromaticity"))
        key = hashlib.sha256(repr((image.size, color)).encode())
    elif "A" not in image.getbands() and "transparency" not in image.info:
        return None, False, None
    # Limit temporary RGBA buffers to a strip instead of copying a second board.
    uniform = key is not None
    reference = None
    left, top, right, bottom = image.width, image.height, 0, 0
    small = True
    rows = max(1, 262144 // image.width)
    for y in range(0, image.height, rows):
        strip = image.crop((0, y, image.width, min(image.height, y + rows)))
        if strip.mode != "RGBA" and (key is not None or "A" not in strip.getbands()):
            strip = strip.convert("RGBA")
        alpha = strip.getchannel("A")
        low, high = alpha.getextrema()
        if small and high:
            # Count every nonzero alpha, including faint marks spanning strips.
            if not low:
                x0, y0, x1, y1 = alpha.getbbox()
                left, top = min(left, x0), min(top, y + y0)
                right, bottom = max(right, x1), max(bottom, y + y1)
                small = 4 * (right - left) <= image.width and 4 * (bottom - top) <= image.height
            else:
                small = False  # One full-width row is enough to rule it out.
        if key is None:
            if not small:
                break
            continue
        if low == 0:
            strip.paste(0, mask=alpha.point([255] + [0] * 255))
        if uniform:
            # Compare every strip with the same RGBA sample. Alpha alone
            # can carry an entire mark even when all RGB values are equal.
            if reference is None:
                reference = tuple((v, v) for v in strip.getpixel((0, 0)))
            uniform = strip.getextrema() == reference
        key.update(strip.tobytes())
    extent = (right - left, bottom - top) if small and right else None
    return key.digest() if key is not None else None, uniform, extent


def verified_artboard_png(url: str, size: tuple[int, int], expected: str | None = None) -> tuple[bytes, str]:
    try:
        data = Path(view_path(url)).read_bytes()
        with Image.open(io.BytesIO(data)) as png:
            matches = png.format == "PNG" and png.size == size
            if matches:
                animated = png.is_animated
                png.verify()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as e:
        raise ValueError("exported artboard PNG could not be read") from e
    if not matches:
        raise ValueError("saved PNG dimensions do not match the artboard")
    digest = hashlib.sha256(data).hexdigest()
    if expected is not None and expected != digest:
        raise ValueError("saved PNG bytes do not match the rendered artboard")
    if animated:
        raise ValueError("expected a static artboard PNG, got multiple frames")
    with _DECODE_LOCK:
        decoded = digest in _DECODED_ARTBOARDS
    if not decoded:
        # verify() checks chunk CRCs, not the compressed pixels. Reopen the
        # very same bytes because Pillow closes the decoder after verify().
        try:
            # Pillow can silently fill missing rows when zlib ends early.
            if not _complete_png_rows(data, size):
                raise ValueError("unexpected PNG scanline length")
            with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
                image.load()
                invisible = _fully_transparent(image)
                if not invisible:
                    pixels, uniform, extent = _pixel_summary(image, data[24])
                    # An ICC profile rules out exact pixel comparisons, not structural hints.
                    # Skip orientation metadata because it can swap the grid axes.
                    grid = None
                    if (not uniform and data[24] <= 8 and "exif" not in image.info
                            and image.width * image.height <= 4096 ** 2):
                        grid = _panel_grid(image)
        except (OSError, SyntaxError, ValueError, zlib.error, Image.DecompressionBombError) as e:
            raise ValueError("exported artboard PNG pixels could not be decoded") from e
        if invisible:
            raise ValueError("Exported artboard PNG is fully transparent. Check layer visibility and placement before exporting again.")
        with _DECODE_LOCK:
            _DECODED_ARTBOARDS[digest] = _DecodedArtboard(pixels, uniform, grid, extent)
            if len(_DECODED_ARTBOARDS) > 32:
                del _DECODED_ARTBOARDS[next(iter(_DECODED_ARTBOARDS))]
    return data, digest


async def _check_export_rows(frame: str, request: dict) -> tuple[str, dict]:
    """Bracket the existing row check with the board revision and the export receipt."""
    from ...bot.self_check import valid_content_revision

    if (not isinstance(frame, str) or not frame.strip() or not isinstance(request, dict)
            or request.keys() - {"ids", "page", *_ROW_INPUTS} or "ids" not in request
            or ("expected_csv" in request) == ("expected_rows" in request)):
        raise ValueError("Use required_rows with cell ids and either expected_csv or expected_rows")
    read = TOOLS["get_canvas"]["handler"]
    snapshot = await read({"export_revisions_for": [frame]})
    revisions = snapshot.get("export_revisions") if isinstance(snapshot, dict) else None
    board = revisions.get(frame) if isinstance(revisions, dict) else None
    revision = board.get("content_revision") if isinstance(board, dict) else None
    if not valid_content_revision(revision):
        raise ValueError("Cannot verify the artboard revision before checking rows")
    result = await read(request)
    if result["frame"] != frame or not result["rows_match"]:
        raise ValueError("Rows do not match this artboard. Use get_canvas with the required_rows fields to inspect.")
    checks = {"rows_checked": result["matching_rows"]}
    for key in ("csv_sha256", "text_box_overlaps", "text_box_overlap_count", "match_row_order", "row_direction",
                "text_box_overflows", "text_box_overflow_count"):
        if key in result:
            checks[key] = result[key]
    return revision, checks


async def _export_artboard(args: dict) -> dict:
    from .. import reviewed_artboard
    from ...bot.self_check import _local_export_url, valid_content_revision

    args = dict(args)
    args.pop(reviewed_artboard.BRIDGE, None)
    args.pop("_attached_image", None)
    upload = args.get("required_upload")
    if "required_upload" in args:
        if ("required_skill_image" in args or not isinstance(upload, str)
                or not re.fullmatch(r"loose:[0-9]+", upload)):
            raise ValueError("Use one required_upload from this chat without required_skill_image")
        args["_attached_image"] = _chat_image_url(upload)
    if "keep_visible" in args:
        if not upload and not isinstance(args.get("required_skill_image"), dict):
            raise ValueError("Export keep_visible requires required_skill_image or required_upload")
        _check_image_detail({"keep_visible": args["keep_visible"]})
    if "absent_text" in args and not _valid_copy_terms(args["absent_text"]):
        raise ValueError("Use 1–12 distinct nonblank absent_text strings of up to 128 UTF-16 units each")
    row_revision, checks, csv_ref = None, {}, None
    args.pop("_row_text_ids", None)
    if "required_rows" in args:
        rows = args.pop("required_rows")
        row_revision, checks = await _check_export_rows(args.get("id"), rows)
        args["_row_text_ids"] = rows["ids"]
        csv_ref = rows.get("expected_csv")
    pin = None
    if reviewed_artboard.BINDING in args:
        authorization = args.pop(reviewed_artboard.BINDING)
        result, pin = await reviewed_artboard.export(BOT_CHAT_ID.get() or "", args, authorization, SLOW_S)
    else:
        result = await _relay_run("export_artboard", args, "", SLOW_S)
    size = (args.get("width"), args.get("height"))
    if (not isinstance(result, dict) or result.get("status") != "done" or result.get("format") != "png" or
            result.get("id") != args.get("id") or (result.get("width"), result.get("height")) != size or
            not _local_export_url(result.get("url"))):
        raise ValueError("artboard export returned no verified PNG")
    if not valid_content_revision(result.get("content_revision")):
        raise ValueError("artboard export returned no valid content revision; reopen the canvas and export again")
    if pin and (result["url"] != pin["url"] or result["content_revision"] != pin["revision"]
                or result.get("sha256") != pin["sha256"]):
        raise ValueError("The artboard export no longer matches the approved review")
    if upload and result.get("upload_checked") != upload:
        raise ValueError("Upload check unavailable. A PNG may have been saved. Refresh the editor and inspect the board.")
    if (upload or "required_text" in args or "required_skill_image" in args) and result.get("layers_checked") is not True:
        raise ValueError("Export layer checks unavailable. A PNG may have been saved. Refresh the editor and inspect the board.")
    if "absent_text" in args:
        count = result.get("absent_text_checked")
        if type(count) is not int or count != len(args["absent_text"]):
            raise ValueError("Removal check unavailable. A PNG may have been saved. Refresh the editor and inspect the board.")
    if "keep_visible" in args and result.get("detail_checked") is not True:
        raise ValueError("Image detail check unavailable. A PNG may have been saved. Refresh the editor and inspect the board.")
    if not valid_content_revision(result["sha256"]):
        raise ValueError("saved PNG bytes do not match the rendered artboard")
    if row_revision is not None and result["content_revision"] != row_revision:
        raise ValueError("Artboard changed after row check. A PNG may have been saved. Recheck before delivery.")
    if pin:
        verified_artboard_png(result["url"], size, result["sha256"])
    else:
        await asyncio.to_thread(verified_artboard_png, result["url"], size, result["sha256"])
    # The board revision does not cover the installed skill's source file.
    if csv_ref is not None:
        try:
            _, digest = await _skill_csv_data(csv_ref)
        except Exception:
            raise ValueError("Cannot recheck CSV. A PNG may have been saved. Verify the source before delivery.") from None
        if digest != checks.get("csv_sha256"):
            raise ValueError("CSV changed during export. A PNG may have been saved. Recheck rows before delivery.")
    return {**result, **checks}


async def _style_text(args: dict) -> dict:
    fields = ("align", "font", "font_size", "font_weight", "line_height", "letter_spacing", "text_stroke")
    update = {key: args[key] for key in fields if key in args}
    if "id" not in args or not update:
        raise ValueError("style_text requires id and at least one text style")
    update["id"] = args["id"]
    return await TOOLS["update_shapes"]["handler"]({"updates": [update]})


TOOLS: dict[str, dict] = {
    name: {"description": spec["description"], "inputSchema": spec["inputSchema"],
           "handler": _relay(name, **spec["relay"])}
    for name, spec in SPECS.items()
}
TOOLS["list_models"]["handler"] = _list_models
TOOLS["export_artboard"]["handler"] = _export_artboard
TOOLS["style_text"]["handler"] = _style_text
TOOLS["wait_generation"] = {
    "description": (
        "Wait for generations started by generate_image, generate_video and the edit tools. ids are the "
        "ids those tools returned. Returns status done with the placed shape ids and URLs of each "
        "result (or its error), or status running when timeout_s (max 170) passed first — then call "
        "it again."),
    "inputSchema": _schema({"ids": _IDS, "timeout_s": {"type": "integer"}}, ["ids"]),
    "handler": _wait_generation,
}

# portrait-studio set replies + single-image redo (api/mcp_tools/portrait.py).
from .portrait import TOOLS as _PORTRAIT_TOOLS  # noqa: E402
TOOLS.update(_PORTRAIT_TOOLS)
