import asyncio
import base64
import hashlib
import io
import logging
import math
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageChops

from .._common import view_path
from ..bot_media import PLANNER_LONG_EDGE
from ..auto_models import UnregisteredModel, choose, dense_typography_choice, load_table, named_or_none, note, registered, relabel_agent_filled_choice, skill_pin, skill_pin_reason, table_runtime_fallback_choice, tool_feature
from ...bot.guide import IMAGE_PROMPT_RULES
from ..gif_image import choice as gif_choice, ensure_args as ensure_gif_args, requests_gif, still_block
from ..svg_image import block_reason as svg_block, choice as svg_choice, ensure_args as ensure_svg_args, requests_svg
from ..mcp_commands import BrowserReplyUncertain, submit_command
from ..wavespeed import compact_models, grouped_models, load_config, model_details
from ._context import BOT_CHAT_ID, MCP_EXTERNAL, PROJECT
from .bot_tools import bot_turn_state, maybe_ask_run_approval

log = logging.getLogger("comfyart")
WAIT_MAX_S = 170
SLOW_S = 90.0
# #1148: a size lock cannot check ±1% when the catalog did not load. Keep the unlocked pick.
_RATIO_UNVERIFIED_EN = "catalog unavailable, ratio not verified"

_FONT = {"type": "string", "minLength": 1, "description": "Font family or comma-separated stack. Include fallbacks for the script and style, e.g. Noto Serif TC, Noto Serif CJK TC, serif. Verify the render."}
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

_PAPER_COLOR = r"^#[0-9a-fA-F]{6}$"
_CROP_SCHEMA = _schema({
    **_CROP_RECT,
    "contrast_against": {"type": "string", "pattern": _PAPER_COLOR},
}, list(_CROP_RECT))

_SKILL_IMAGE = _schema({
    "id": {"type": "string"},
    "path": {"type": "string", "description": "Exact relative image path from skill(action='resources')."},
}, ["id", "path"])
_IMAGE_PATH_NOTE = (
    "The images array contains preview URLs. Use skill(action='resources', id=...) for relative paths, "
    "then skill(action='read', id=..., path=...) for the skill_image selector."
)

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


def _preview_margins(image, paper):
    # Match contrastMargins on the scaled RGBA tile against its own paper.
    background = Image.new("RGB", image.size, paper)
    composite = background.copy()
    composite.paste(image, mask=image)
    r, g, b = ImageChops.difference(composite, background).split()
    peak = ImageChops.lighter(ImageChops.lighter(r, g), b)
    bounds = peak.point(lambda v: 255 if v >= 64 else 0).getbbox()
    if bounds is None:
        return None
    left, top, right, bottom = bounds
    return {"left": left, "top": top, "right": image.width - right, "bottom": image.height - bottom}


def _with_thumbnail(result: dict, width: int, limit: int, *, fit: bool = False) -> dict:
    """Both views use the same browser capture, even if the board is being edited."""
    blocks = result.get("_images") or []
    if len(blocks) != 1:
        raise ValueError("Expected a single canvas preview for thumbnail_width")
    raw = base64.b64decode(blocks[0]["data"], validate=True)
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as image:
        if image.size != (result.get("width"), result.get("height")) or max(image.size) > limit:
            raise ValueError("Canvas preview does not match its reported size or exceeds max_px")
        if fit:
            # A placed image can render much smaller than its delivery receipt suggests.
            if image.width == 1:
                return {**result, "image_order": ["overview"]}
            width = min(width, image.width // 2)
        if image.width <= width:
            raise ValueError(f"thumbnail_width must be smaller than the rendered width ({image.width}px)")
        height = max(1, int(image.height * width / image.width + 0.5))
        # Expand palettes and color keys first so transparent colors cannot bleed into edges.
        preview = image.convert("RGBA").resize((width, height), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        preview.save(buf, "PNG")
    thumb = {"data": base64.b64encode(buf.getvalue()).decode("ascii"), "mime": "image/png"}
    return {**result, "thumbnail": {"width": width, "height": height},
            "image_order": ["thumbnail", "overview"], "_images": [thumb, blocks[0]]}


def _pack_crop_rows(sizes, limit):
    """Fit native crops in request order. Six crops allow at most 32 row layouts."""
    if max(max(size) for size in sizes) + 4 > limit:
        return None
    best = None
    packed = None
    for breaks in range(1 << (len(sizes) - 1)):
        rows = [[]]
        for i, size in enumerate(sizes):
            if i and breaks & (1 << (i - 1)):
                rows.append([])
            rows[-1].append(size)
        width = max(sum(w + 4 for w, _ in row) for row in rows)
        heights = [max(h for _, h in row) + 4 for row in rows]
        height = sum(heights)
        score = (max(width, height), width * height, len(rows))
        if score[0] > limit or (best is not None and score >= best):
            continue
        positions = []
        y = 0
        for row, row_height in zip(rows, heights):
            x = 2
            for w, h in row:
                positions.append((x, y + (row_height - h) // 2))
                x += w + 4
            y += row_height
        best = score
        packed = ((width, height), positions)
    return packed


def _compose_sheet(previews, columns, side, sizes=None, compact=False, row_heights=None, packed=None):
    images = []
    for i, (shape_id, data, info) in enumerate(previews):
        with Image.open(io.BytesIO(base64.b64decode(data, validate=True)), formats=["PNG"]) as image:
            if isinstance(shape_id, dict) and image.size != info["_preview_size"]:
                raise ValueError("Installed image dimensions do not match the preview")
            if sizes and image.size != sizes[i]:
                raise ValueError(f"Unexpected tile size for {shape_id}, expected {sizes[i]}")
            if not sizes and max(image.size) > side - 4:
                raise ValueError("Canvas preview exceeded its requested size")
            images.append(image.convert("RGBA"))

    # max_px is a ceiling. Keep the grid and two-pixel gutters, without
    # stretching small detail crops or changing whole-image sheet dimensions.
    cell_w = cell_h = side
    if sizes or compact:
        cell_w = max(image.width for image in images) + 4
        cell_h = max(image.height for image in images) + 4
    if row_heights is None:
        row_heights = [cell_h] * math.ceil(len(images) / columns)
    sheet_size = packed[0] if packed else (columns * cell_w, sum(row_heights))
    sheet = Image.new("RGB", sheet_size, "#e5e5e5")
    tiles = []
    for i, ((shape_id, _, info), image) in enumerate(zip(previews, images)):
        if packed:
            x, y = packed[1][i]
        else:
            x = (i % columns) * cell_w + (cell_w - image.width) // 2
            row = i // columns
            y = sum(row_heights[:row]) + (row_heights[row] - image.height) // 2
        if "contrast_against" in info:
            sheet.paste(info["contrast_against"], (x, y, x + image.width, y + image.height))
        sheet.paste(image, (x, y), image)
        tile = dict(info, x=x, y=y, width=image.width, height=image.height)
        if isinstance(shape_id, dict):
            tile.pop("_preview_size")
            tile["skill_image"] = shape_id
        else:
            tile["id"] = shape_id
        if "contrast_against" in info:
            rect = info["crop"]
            if image.size != (rect["width"], rect["height"]):
                tile["preview_contrast_margins_px"] = _preview_margins(image, info["contrast_against"])
        tiles.append(tile)
        image.close()
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")
    return {"width": sheet.width, "height": sheet.height, "tiles": tiles,
            "_images": [{"data": base64.b64encode(buffer.getvalue()).decode("ascii"), "mime": "image/png"}]}


def crop_preview_size(crop, width):
    """Translate a display width to the native previewPixels long-side limit."""
    w, h = crop.get("width"), crop.get("height")
    if not all(type(n) is int and 0 < n < 2**53 for n in (width, w, h)) or width > w:
        raise ValueError("Use positive integer dimensions and do not enlarge the source crop")
    # Match Math.round, including half pixels, with one browser resample.
    height = max(1, int(h * (width / w) + 0.5))
    if max(width, height) > 2048:
        raise ValueError("Reduce preview width to keep the long side within 2048 px")
    return width, height


def _check_preview_size(data, size):
    if not isinstance(data, str) or len(data) > 24 * 1024 * 1024:
        raise ValueError("Expected a bounded PNG preview")
    try:
        with Image.open(io.BytesIO(base64.b64decode(data, validate=True)), formats=["PNG"]) as image:
            if image.size != size:
                raise ValueError("Unexpected PNG size for preview_width")
            image.load()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Unreadable PNG for preview_width") from exc


_SHEET_LIMIT = 2048


def _fit_rows(sizes, column_counts, limit):
    cell_width = max(w for w, _ in sizes) + 4
    needed = _SHEET_LIMIT + 1
    for count in column_counts:
        heights = [max(h for _, h in sizes[i:i + count]) + 4
                   for i in range(0, len(sizes), count)]
        span = max(count * cell_width, sum(heights))
        if span <= limit:
            return (sizes, count, heights), span
        needed = min(needed, span)
    return None, needed


def _tile_layout(crops, width, columns, limit):
    if not crops or type(width) is not int or width < 1:
        raise ValueError("tile_width requires tile_crops and a positive integer width")
    if any(max(c["width"], c["height"]) >= 2**53 for c in crops):
        raise ValueError("Use safe integer crop dimensions")
    source_width = min(c["width"] for c in crops)
    ceiling = min(limit - 4, source_width)
    retry = ""
    if width <= min(_SHEET_LIMIT - 4, source_width):
        layout, needed = _fit_tiles(crops, width, columns, limit)
        if layout:
            return layout
        if needed <= _SHEET_LIMIT:
            retry = f" To keep tile_width, use max_px={needed}."

    # Both cell dimensions are nondecreasing. Search only on failure and use
    # the renderer's exact rounding and gutter rules for the suggested width.
    low, high = 0, min(width - 1, ceiling)
    while low < high:
        mid = (low + high + 1) // 2
        if _fit_tiles(crops, mid, columns, limit)[0]:
            low = mid
        else:
            high = mid - 1
    if low:
        raise ValueError(
            "Requested width would enlarge a crop or exceed the sheet. For these rectangles "
            f"at the {limit} px limit, use tile_width={low} or smaller. Keep ids and tile_crops in order.{retry}"
        )
    raise ValueError("No equal width fits. Omit tile_width or compare fewer crops." + retry)


def _fit_tiles(crops, width, columns, limit):
    max_columns = min(len(crops), limit // (width + 4))
    sizes = []
    for crop in crops:
        w, h = crop["width"], crop["height"]
        # Keep the same order of operations as previewPixels for landscape crops.
        height = max(1, int(h * (width / w) + 0.5))
        sizes.append((width, height))
    # Keep the usual layout when possible. Tall crops may need more columns,
    # while wide crops may fit only when stacked.
    max_rows = limit // (max(h for _, h in sizes) + 4)
    if max_rows * max_columns >= len(crops):
        min_columns = math.ceil(len(crops) / max_rows)
        return (sizes, min(max(columns, min_columns), max_columns), None), None

    # Splitting tall neighbors across rows can make a wider grid taller.
    # Consider every column count, including wider grids for the retry hint.
    return _fit_rows(sizes, range(len(sizes), 0, -1), limit)


def crop_measurements(sw, sh, x, y, width, height):
    """Measure a validated crop in source pixels, independent of preview scaling."""
    return {
        "crop_area_percent": round(100 * width * height / (sw * sh), 4),
        "crop_margins_px": {"left": x, "top": y, "right": sw - x - width, "bottom": sh - y - height},
    }


def _interior_gaps(occupied):
    """Up to four widest internal runs, half-open and ordered along the axis."""
    marks = [i for i, present in enumerate(occupied) if present]
    gaps = [[a + 1, b] for a, b in zip(marks, marks[1:]) if b > a + 1]
    return sorted(sorted(gaps, key=lambda gap: gap[1] - gap[0], reverse=True)[:4])


def _preview_measurements(data, paper, width, height):
    """Use the rendered crop, not the editor's text boxes or the original 1x margins."""
    if (not isinstance(paper, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", paper)
            or not all(type(n) is int and 1 <= n <= 2048 for n in (width, height))
            or not isinstance(data, str) or len(data) > 24 * 1024 * 1024):
        return None
    try:
        with Image.open(io.BytesIO(base64.b64decode(data, validate=True)), formats=["PNG"]) as image:
            if image.size != (width, height):
                return None
            bg = Image.new("RGBA", image.size, paper)
            shown = Image.alpha_composite(bg, image.convert("RGBA"))
            r, g, b, _ = ImageChops.difference(shown, bg).split()
            # Use the same per-channel threshold as contrastMargins in botLayout.ts.
            peak = ImageChops.lighter(ImageChops.lighter(r, g), b)
            histogram = peak.histogram()
            columns, rows = peak.point(lambda n: 255 if n >= 64 else 0).getprojection()
            return {
                "preview_gaps_px": {"x": _interior_gaps(columns), "y": _interior_gaps(rows)},
                "preview_paper": {
                    "near_px": sum(histogram[:11]),
                    "contrast_px": sum(histogram[64:]),
                    "total_px": width * height,
                },
            }
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def _tile_source(shape_id, reply, crop):
    info = {"crop": crop} if crop else {}
    sw, sh = reply.get("source_width"), reply.get("source_height")
    if reply.get("skill_image" if isinstance(shape_id, dict) else "id") != shape_id or not all(type(n) is int and 0 < n < 2**53 for n in (sw, sh)):
        return info
    if crop:
        if crop["x"] + crop["width"] > sw or crop["y"] + crop["height"] > sh:
            return info
        info.update(crop_measurements(sw, sh, **crop))
    return dict(info, source_width=sw, source_height=sh)


def _tile_contrast(shape_id, reply, rect, paper):
    # The browser measures the source before resizing. A missing field from
    # an older renderer is different from an explicitly empty measurement.
    margins = reply.get("contrast_margins_px")
    if "contrast_margins_px" not in reply or (margins is not None and (
            not isinstance(margins, dict) or margins.keys() != {"left", "top", "right", "bottom"}
            or any(type(v) is not int or v < 0 for v in margins.values())
            or margins["left"] + margins["right"] >= rect["width"]
            or margins["top"] + margins["bottom"] >= rect["height"])):
        raise ValueError(f"Unconfirmed contrast margins for {shape_id}")
    # Use pixel edges in the original source, independent of sheet padding and zoom.
    box = None
    if margins is not None:
        left = rect["x"] + margins["left"]
        top = rect["y"] + margins["top"]
        right = rect["x"] + rect["width"] - margins["right"]
        bottom = rect["y"] + rect["height"] - margins["bottom"]
        box = dict(left=left, top=top, right=right, bottom=bottom,
                   center_x=(left + right) / 2, center_y=(top + bottom) / 2)
    return {"contrast_against": paper, "contrast_margins_px": margins, "source_contrast_box_px": box}


def _chat_images(ids: list[str]) -> dict[str, str]:
    """Resolve all requested aliases against one chat snapshot before any previews."""
    from ..bot_turns import loose_src_map

    if MCP_EXTERNAL.get() or not BOT_CHAT_ID.get():
        raise ValueError("Use a chat image id only in its chat")
    sources = loose_src_map(BOT_CHAT_ID.get(), images_only=True, history=True)
    images = {}
    for alias in ids:
        url = sources.get(alias, "")
        if not url.startswith("/api/view?") or not parse_qs(urlsplit(url).query).get("filename"):
            raise ValueError("No matching image upload in this chat")
        images[alias] = url
    return images


def _sheet_skill_images(refs):
    """Only the installed skill resolver may turn these selectors into images."""
    if not isinstance(refs, list) or not 1 <= len(refs) <= 6:
        raise ValueError("Use 1–6 installed image selectors in skill_images")
    for ref in refs:
        if (not isinstance(ref, dict) or ref.keys() != {"id", "path"}
                or any(not isinstance(s, str) or not s.strip() or re.search(r"[\\\x00-\x1f]", s)
                       for s in ref.values())
                or "/" in ref["id"] or ref["id"] in (".", "..")
                or re.match(r"^[a-zA-Z][\w+.-]*:", ref["path"])
                or any(p in ("", ".", "..") for p in ref["path"].split("/"))):
            raise ValueError("Use the installed skill id and exact bundle-relative image path")
    return refs


def _installed_preview(ref, reply, crop, limit):
    """Bind the returned pixels to the installed file and requested source rectangle."""
    if (not isinstance(ref, dict) or not isinstance(reply, dict)
            or reply.get("skill_image") != ref or reply.get("id") is not None):
        raise ValueError("This client cannot preview that installed image. Refresh the canvas.")
    rect = None
    if crop is not None:
        if not isinstance(crop, dict) or any(type(crop.get(k)) is not int or crop[k] < spec["minimum"]
                                             for k, spec in _CROP_RECT.items()):
            raise ValueError("Invalid installed image crop")
        rect = {k: crop[k] for k in _CROP_RECT}
    if reply.get("crop") != rect or (rect and any(type(v) is not int for v in reply["crop"].values())):
        raise ValueError("This client did not return the requested installed image crop")
    info = _tile_source(ref, reply, rect)
    if "source_width" not in info or not reply.get("png") or type(limit) is not int or limit < 1:
        raise ValueError("Unconfirmed installed image dimensions")
    w, h = (rect["width"], rect["height"]) if rect else (info["source_width"], info["source_height"])
    scale = min(1, min(2048, limit) / max(w, h))
    size = tuple(max(1, int(n * scale + 0.5)) for n in (w, h))
    if (any(type(reply.get(k)) is not int for k in ("width", "height"))
            or (reply["width"], reply["height"]) != size):
        raise ValueError("Invalid installed image preview size")
    return dict(info, _preview_size=size)


async def _contact_sheet(args, timeout):
    refs = _sheet_skill_images(args["skill_images"]) if "skill_images" in args else []
    ids = args.get("ids", [])
    if (set(args) - {"ids", "max_px", "tile_crops", "tile_width", "skill_images"} or not isinstance(ids, list)
            or not 2 <= len(ids) + len(refs) <= 6):
        raise ValueError("Use 2–6 distinct shapes, chat images or regions without crop or skill_image for a contact sheet")
    # Same order in the request, rendering loop, tile receipts and planner caption.
    sources = refs + ids
    invalid = [f"ids[{i}]" for i, sid in enumerate(ids)
               if not isinstance(sid, str) or not re.fullmatch(r"shape:\S+|loose:[0-9]+", sid)]
    if invalid:
        raise ValueError(
            f"Invalid {', '.join(invalid)}. Copy each full canvas ID including shape: from the "
            "request or get_canvas, or use loose:N for an image in this chat. Never guess IDs."
        )
    keys = [(ref["id"], ref["path"]) for ref in refs] + ids
    if "tile_crops" not in args and len(set(keys)) != len(keys):
        raise ValueError("Use distinct IDs for whole previews. Repeat an ID only for different tile_crops.")
    crops = args.get("tile_crops")
    if "tile_crops" in args:
        if not isinstance(crops, list) or len(crops) != len(sources):
            raise ValueError("Supply one tile_crops rectangle per id or installed image, skill_images first")
        for rect in crops:
            if (not isinstance(rect, dict) or rect.keys() - {"contrast_against"} != _CROP_RECT.keys()
                    or any(type(rect[k]) is not int or rect[k] < field["minimum"] for k, field in _CROP_RECT.items())):
                raise ValueError("Invalid tile_crops rectangle")
            if "contrast_against" in rect and (not isinstance(rect["contrast_against"], str)
                                               or not re.fullmatch(_PAPER_COLOR, rect["contrast_against"])):
                raise ValueError("tile_crops contrast_against must be a #RRGGBB color")
        regions = {(sid, *(rect[k] for k in _CROP_RECT)) for sid, rect in zip(keys, crops)}
        if len(regions) != len(keys):
            raise ValueError("Use distinct regions for repeated shape ids")
    limit = args.get("max_px", 1024)
    if type(limit) is not int or limit < 128:
        raise ValueError("A contact sheet needs max_px of at least 128")
    columns = 2 if len(ids) + len(refs) <= 4 else 3
    limit = min(limit, _SHEET_LIMIT)
    sizes = row_heights = packed = None
    if "tile_width" in args:
        sizes, columns, row_heights = _tile_layout(crops, args["tile_width"], columns, limit)
    elif crops:
        # Prevent both per-tile shrinking and a second resize of the assembled
        # planner preview. Change the grid only if every crop fits at 1:1.
        budget = min(limit, PLANNER_LONG_EDGE)
        native = [(rect["width"], rect["height"]) for rect in crops]
        if max(max(size) for size in native) + 4 > budget // columns:
            counts = sorted(range(1, len(native) + 1), key=lambda n: abs(n - columns))
            layout, _ = _fit_rows(native, counts, budget)
            if layout:
                sizes, columns, row_heights = layout
            else:
                # A wide crop need not reserve the same width for every neighbor.
                packed = _pack_crop_rows(native, budget)
                if packed:
                    sizes = native
    uploads = [sid for sid in ids if sid.startswith("loose:")]
    attached = _chat_images(uploads) if uploads else {}
    side = limit // columns
    previews = []
    # Share one command budget. Do not silently drop a failed tile or shift later positions.
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    for i, shape_id in enumerate(sources):
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise ValueError("Contact sheet timed out. Review fewer items together.")
        installed = isinstance(shape_id, dict)
        options = {"skill_image": shape_id} if installed else {"ids": [shape_id]}
        options["max_px"] = max(sizes[i]) if sizes else side - 4
        if not installed and shape_id in attached:
            options["_attached_image"] = attached[shape_id]
        if crops:
            options["crop"] = crops[i]
        reply = await submit_command("view_canvas", options, PROJECT.get(), remaining, chat=BOT_CHAT_ID.get())
        rect = {k: crops[i][k] for k in _CROP_RECT} if crops else None
        if installed:
            info = _installed_preview(shape_id, reply, rect, options["max_px"])
        else:
            # Only legacy whole-shape previews may omit source metadata.
            info = _tile_source(shape_id, reply, rect)
            if reply.get("skill_image") is not None:
                raise ValueError("Unexpected installed image for a canvas tile")
            if shape_id in attached and "source_width" not in info:
                raise ValueError(f"Unconfirmed attachment for {shape_id}")
            if not crops and (reply.get("id") not in (None, shape_id) or reply.get("crop") is not None):
                raise ValueError(f"Unexpected preview for {shape_id}: expected the whole shape")
            if rect and (reply.get("id") != shape_id or reply.get("crop") != rect):
                raise ValueError(f"Unconfirmed crop for {shape_id}")
        if not reply.get("png"):
            raise ValueError(f"No preview for {shape_id}")
        if crops and "contrast_against" in crops[i]:
            if "source_width" not in info:
                raise ValueError(f"Unconfirmed source for {shape_id}")
            info.update(_tile_contrast(shape_id, reply, rect, crops[i]["contrast_against"]))
        previews.append((shape_id, reply["png"], info))
    return await asyncio.to_thread(
        _compose_sheet, previews, columns, side, sizes, compact=bool(crops), row_heights=row_heights, packed=packed,
    )


def _text_box_overlaps(shapes: list) -> list[list[str]]:
    """Compare page bounds within this browser batch, not glyphs or line spacing."""
    frames = {}
    pairs = []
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
                pairs.append([other, sid])
                if len(pairs) == 8:
                    return pairs
        siblings.append((sid, x, y, x + w, y + h))
    return pairs


def _sample_preview(result: dict, points: list[dict]) -> list[dict]:
    """Measure the same rendered pixels as the preview, including any crop or flip."""
    images = result.get("_images")
    if not isinstance(images, list) or len(images) != 1 or images[0].get("mime") != "image/png":
        raise ValueError("Sampling requires one PNG preview")
    encoded = images[0].get("data")
    if not isinstance(encoded, str) or len(encoded) > 24 * 1024 * 1024:
        raise ValueError("Invalid or oversized canvas preview")
    try:
        with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True)), formats=["PNG"]) as png:
            if max(png.size) > 2048 or png.size != (result.get("width"), result.get("height")):
                raise ValueError("Unverified canvas preview dimensions")
            if any(p["x"] >= png.width or p["y"] >= png.height for p in points):
                raise ValueError(f"Use preview pixels x=0..{png.width - 1}, y=0..{png.height - 1}")
            with png.convert("RGBA") as rgba:
                samples = []
                for point in points:
                    r, g, b, a = rgba.getpixel((point["x"], point["y"]))
                    samples.append({**point, "hex": f"#{r:02X}{g:02X}{b:02X}" if a else None, "alpha": a})
                return samples
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Could not decode the canvas preview for sampling") from exc


def _review_inputs(args: dict) -> tuple:
    """Snapshot ordered inputs before any reference resolution or locking."""
    return tuple(tuple(v) if isinstance(v, list) else v
                 for v in (args.get("base"), args.get("refs", []), args.get("ref_modes", [])))


def _unbound_review(result: dict) -> dict:
    # A replay or a rewritten request cannot vouch for the caller's reference list.
    # Never echo resolved uploads or private URLs into the tool transcript.
    return {**result, "review_inputs_unverified": True} if result.get("ids") else result


def _preview_url(value: object) -> bool:
    return isinstance(value, str) and value.startswith("/api/view?")


def _relay(action: str, *, timeout: float = 20.0, approval: str = ""):
    async def handler(args: dict) -> dict:
        args = dict(args)
        points = None
        if action == "view_canvas" and "sample_points" in args:
            points = args.pop("sample_points")
            if (args.get("contact_sheet") or not isinstance(points, list) or not 1 <= len(points) <= 12
                    or any(not isinstance(p, dict) or p.keys() != {"x", "y"}
                           or any(type(v) is not int or v < 0 for v in p.values()) for p in points)):
                raise ValueError("Use 1–12 integer sample_points {x,y} on one preview, not a contact sheet")
        if action == "skill" and args.get("action") == "read":
            image_ref = args
        elif action in ("view_canvas", "place_image"):
            image_ref = args.get("skill_image")
        else:
            image_ref = None
        if isinstance(image_ref, dict) and _preview_url(image_ref.get("path")):
            raise ValueError("Expected a bundle-relative path. " + _IMAGE_PATH_NOTE)
        requested_inputs = _review_inputs(args) if action == "generate_image" else None
        thumbnail_width = None
        fit = "thumbnail_max_width" in args
        if action == "view_canvas" and (fit or "thumbnail_width" in args):
            key = "thumbnail_max_width" if fit else "thumbnail_width"
            ids, width, limit = args.get("ids"), args.pop(key), args.get("max_px", 1024)
            if (not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str)
                    or not re.fullmatch(r"shape:\S+", ids[0]) or set(args) - {"ids", "max_px"}):
                raise ValueError(f"{key} requires one whole canvas shape or frame and optional max_px and sample_points")
            if type(width) is not int or type(limit) is not int or not 1 <= width < limit <= PLANNER_LONG_EDGE:
                raise ValueError(f"Use integer pixels with 1 <= {key} < max_px <= {PLANNER_LONG_EDGE}")
            thumbnail_width = width
        if action == "view_canvas" and "html_viewport" in args:
            viewport = args["html_viewport"]
            ids = args.get("ids")
            if (set(args) - {"ids", "html_viewport", "max_px"} or not isinstance(ids, list)
                    or len(ids) != 1 or not isinstance(ids[0], str) or not re.fullmatch(r"shape:\S+", ids[0])
                    or not isinstance(viewport, dict) or viewport.keys() != {"width", "height"}
                    or any(type(n) is not int or not 1 <= n <= 2048 for n in viewport.values())
                    or type(args.get("max_px", 1024)) is not int or args.get("max_px", 1024) < 1):
                raise ValueError("html_viewport requires one HTML id and integer width and height from 1 to 2048")
        if action == "view_canvas" and args.pop("contact_sheet", False) is True:
            return await _contact_sheet(args, timeout)
        if action == "view_canvas" and "skill_images" in args:
            raise ValueError("skill_images requires contact_sheet=true")
        if action == "view_canvas" and ("tile_crops" in args or "tile_width" in args):
            raise ValueError("tile_crops and tile_width require contact_sheet=true")
        preview_size = None
        crop = args.get("crop")
        if action == "view_canvas" and isinstance(crop, dict) and "preview_width" in crop:
            ids = args.get("ids")
            single = (isinstance(ids, list) and len(ids) == 1 and isinstance(ids[0], str) and ids[0]
                      if "skill_image" not in args else "ids" not in args and isinstance(args["skill_image"], dict))
            if "max_px" in args or not single:
                raise ValueError("Use crop.preview_width with one id or skill_image and no max_px")
            if any(type(crop.get(k)) is not int or crop[k] < spec["minimum"] for k, spec in _CROP_RECT.items()):
                raise ValueError("Use an integer-pixel crop rectangle with preview_width")
            preview_size = crop_preview_size(crop, crop["preview_width"])
            args["max_px"] = max(preview_size)
            args["crop"] = {k: v for k, v in crop.items() if k != "preview_width"}
        if action == "get_canvas" and MCP_EXTERNAL.get():
            args.pop("_verify_texts", None)
            args.pop("_verify_motif", None)
        if action == "add_text":
            _validate_text_style(args)
        if action == "update_shapes" and isinstance(args.get("updates"), list):
            for update in args["updates"]:
                if not isinstance(update, dict):
                    continue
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
                        raise ValueError("Use contact_sheet=true to compare chat images with other images or shapes")
                    source = ids[0]
                    if "skill_image" in args:
                        raise ValueError("Use a chat image id only in its chat and without skill_image")
                    args["_attached_image"] = _chat_images(ids)[source]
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
                return _unbound_review(blocked_multi)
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
            result = await _relay_run(action, args, fallback_for, timeout, requested_inputs=requested_inputs)
        except UnregisteredModel as e:
            # #712: an unregistered table model is an explicit error, never a silent swap to another model
            log.error("%s", e)
            return {"status": "failed", "generation_succeeded": False, "error": str(e), "kind": "unregisteredModel",
                    "user_message": _unregistered_copy()}
        if preview_size is not None and "skill_image" not in args:
            images = result.get("_images")
            rect = {k: crop[k] for k in _CROP_RECT}
            if (result.get("id") != ids[0] or result.get("crop") != rect
                    or (result.get("width"), result.get("height")) != preview_size or not images):
                raise ValueError("Unconfirmed crop or dimensions for preview_width")
            await asyncio.to_thread(_check_preview_size, images[0]["data"], preview_size)
        if points:
            result["color_samples"] = await asyncio.to_thread(_sample_preview, result, points)
        if thumbnail_width is not None:
            return await asyncio.to_thread(_with_thumbnail, result, thumbnail_width, limit, fit=fit)
        if action == "get_canvas" and result.get("page") and isinstance(result.get("shapes"), list):
            overlaps = _text_box_overlaps(result["shapes"])
            if overlaps:
                return {**result, "text_box_overlaps": overlaps}
        if action == "skill":
            from ...bot.skill_output import apply_agent_visible_skill_read
            result = apply_agent_visible_skill_read(result, args)
            # Preserve preview URLs for clients. Uploaded filenames cannot recover bundle directories.
            if (args.get("action") == "read" and not args.get("path") and isinstance(result, dict)
                    and "resources_note" not in result and isinstance(result.get("images"), list)
                    and any(_preview_url(url) for url in result["images"])):
                return {**result, "resources_note": _IMAGE_PATH_NOTE}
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


async def _relay_run(action: str, args: dict, fallback_for: str, timeout: float,
                     *, requested_inputs: tuple | None = None) -> dict:
    from .. import product_packaging
    from .. import multi_angle
    multi_meta = None
    if action == "generate_image":
        args, blocked_multi = multi_angle.prepare(args)
        if blocked_multi is not None:
            return _unbound_review(blocked_multi)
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
            from ...bot.ref_orientation import ref_image_bytes
            ref_image = ref_image_bytes(args.get("refs"))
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
            return _unbound_review(replay)
    changed_inputs = requested_inputs is not None and _review_inputs(args) != requested_inputs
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
    # A stale client can return a valid PNG of an empty iframe. Track only
    # HTML identities reported by this turn's editor, never source or pixels.
    _, turn = bot_turn_state()
    known = getattr(turn, "html_ids", None)
    if known is not None:
        if action == "place_html" and isinstance(result.get("id"), str):
            known.add(result["id"])
        elif action == "get_canvas":
            known.update(row["id"] for row in result.get("shapes") or []
                         if isinstance(row, dict) and row.get("type") == "ca-html" and isinstance(row.get("id"), str))
    ids = args.get("ids")
    html_target = (known and isinstance(ids, list) and len(ids) == 1
                   and isinstance(ids[0], str) and ids[0] in known)
    if action == "view_canvas" and (html_target or "html_viewport" in args or "html_static" in result):
        # Never label a generic export or another shape's pixels as a page preview.
        viewport = result.get("html_viewport")
        if (result.get("html_static") is not True or not result.get("id")
                or args.get("ids") != [result["id"]] or not result.get("png")
                or not isinstance(viewport, dict) or viewport.keys() != {"width", "height"}
                or any(type(n) is not int or not 1 <= n <= 2048 for n in viewport.values())
                or viewport != args.get("html_viewport", viewport)):
            raise ValueError("Cannot verify the static HTML preview. Use a matching frontend build or inspect the page in Preview.")
        result["review_hint"] = ("Static approximation only. Scripts, external assets and unsupported content "
                                 "are excluded. Use html_viewport for another screen size and Preview for interactions.")
    if action == "view_canvas" and "skill_image" in args:
        if "crop" in args:
            if not isinstance(args["crop"], dict) or "ids" in args:
                raise ValueError("Use a crop rectangle with skill_image alone")
            info = _installed_preview(args["skill_image"], result, args["crop"], args.get("max_px", 1024))
            await asyncio.to_thread(_check_preview_size, result["png"], info["_preview_size"])
        elif (not isinstance(args["skill_image"], dict) or result.get("skill_image") != args["skill_image"]
              or result.get("id") is not None or result.get("crop") is not None):
            raise ValueError("This client cannot preview that installed image. Refresh the canvas.")
    if action == "view_canvas":
        # Only report counts computed from this request's matching PNG.
        result.pop("preview_paper", None)
    image = result.pop("png", None)
    if image:
        result["_images"] = [{"data": image, "mime": "image/png"}]
        crop = args.get("crop")
        if (action == "view_canvas" and isinstance(crop, dict) and "contrast_against" in crop
                and ("skill_image" in args or (result.get("id") and args.get("ids") == [result["id"]]))
                and result.get("crop") == {k: crop.get(k) for k in ("x", "y", "width", "height")}):
            measurements = await asyncio.to_thread(
                _preview_measurements, image, crop["contrast_against"], result.get("width"), result.get("height")
            )
            if measurements is not None:
                result.update(measurements)
        if action == "view_canvas" and isinstance(args.get("ids"), list) and len(args["ids"]) > 1:
            result["layout_hint"] = (
                "One canvas layout. Overlapping layers may hide entire images. To inspect independent "
                "designs, use contact_sheet=true with 2–6 distinct shape IDs per sheet."
            )
    return _unbound_review(result) if changed_inputs else result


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


SPECS: dict[str, dict] = {
    "get_canvas": _tool(
        "Start with get_canvas({}) to discover IDs. Do not guess page or shape IDs. "
        "List the open project: pages, the current page's frames and shapes (id, type, name or text, "
        "x/y/width/height, parent, ca-shape kind (arrows are paths), editable text font (requested family)/font_size/font_weight/line_height/letter_spacing/text_color, image or video URL and original pixel size, "
        "image crop (normalized left/top/right/bottom on the original as in place_image, omitted for an untrimmed default), "
        "flip_x/flip_y when mirrored, generation prompt, the text of "
        "imported PDF pages), the selection, the linked "
        "brand kit and running generations. page selects another page by id or name. "
        "ids restricts shapes to matching IDs on that page. If next_offset is present, repeat with the "
        "same page and filters and offset=next_offset for more shapes. Restart after edits. "
        "Optional text_box_overlaps lists up to 8 pairs of text IDs with intersecting bounds in the "
        "same frame in this batch. Check with view_canvas before adjusting; overlap can be intentional. "
        "With export_revisions_for, return only the specified artboards' ids, sizes and content revisions.",
        {"page": {"type": "string"}, "ids": _IDS, "offset": {"type": "integer", "minimum": 0},
         "export_revisions_for": _IDS}),
    "view_canvas": _tool(
        "Preview an installed image before placement with skill_image {id, path} without ids. "
        "For a PNG or JPEG detail use crop in original pixels. "
        "Preview one attached image with ids=['loose:0'] before placement. For a crop use the original "
        "pixel dimensions from that preview. Mix chat images with canvas IDs only with contact_sheet=true. "
        "One HTML id previews the initial static layout at its placed size. Override with "
        "html_viewport={width,height} in CSS pixels (1–2048 per side). "
        "Only inline CSS and embedded PNG, JPEG or WebP images are supported. No scripts or network. "
        "Otherwise render real pixels of the current page (default), of some shapes or frames (ids), so you can "
        "see layout and results. Multiple IDs render together in place and may hide one another. "
        "For independent designs use contact_sheet=true. max_px caps the long side (default 1024). "
        "For one crop-ready id, use "
        "source_width and source_height from the overview for crop coordinates, not preview or bounds size. "
        "For a canvas crop, pass one upright "
        "artboard or static project image id and an integer-pixel rectangle from its top left. Use 1x "
        "artboard coordinates or the image's original pixels (get_canvas pixels, not displayed width/height). "
        "An uncropped, unflipped image shows source detail alone. Use its artboard for the layout. "
        "Crop happens before scaling to max_px and saves no export. "
        "To check callout alignment, compare matching crops of the "
        "unmarked source and the artboard at the target detail. For a mark on plain paper, crop tightly to its placed rectangle and set crop.contrast_against to "
        "the background #RRGGBB. contrast_margins_px counts clear pixels per side at 1x before scaling "
        "(any RGB channel differs by at least 64 after compositing, null if none). Check zero edges "
        "against the original for cut strokes; intentional bleed is fine. "
        "With contrast_against, preview_gaps_px gives up to four widest internal clear strips per axis "
        "at returned PNG size, using the same threshold. x spans full-height columns, y full-width rows. "
        "Intervals [start,end) are relative to the preview, in position order. "
        "With contrast_against, the planner sees transparency over that color. The source PNG is unchanged. "
        "preview_paper counts returned PNG pixels by largest absolute RGB "
        "channel difference from the flat background after compositing: near_px for 0-10, contrast_px "
        "for 64 or more, total_px for all. Inspect the crop to distinguish texture from obstructions.",
        {"ids": _IDS, "skill_image": _SKILL_IMAGE, "max_px": {"type": "integer"},
         "sample_points": {"type": "array", "minItems": 1, "maxItems": 12,
             "items": _schema({k: {"type": "integer", "minimum": 0} for k in ("x", "y")}, ["x", "y"]),
             "description": "For an exact palette, sample the returned PNG at zero-based pixels from top left "
             "(after crop and scaling, before model resizing). With two sizes use overview coordinates. "
             "No contact sheets. color_samples returns x, y, "
             "hex (#RRGGBB or null if transparent) and alpha (0–255) in order."},
         "thumbnail_max_width": {"type": "integer", "minimum": 1, "description":
             "Instead of thumbnail_width for flexible review. Same inputs, but use at most half the actual "
             "render width. A one-pixel-wide render returns only the overview. Check returned sizes."},
         "thumbnail_width": {"type": "integer", "minimum": 1, "description":
             "With one whole canvas shape or frame and optional max_px and sample_points. Return two images from one "
             "capture, thumbnail first at this exact width, then the overview (width and height). "
             "Use less than the rendered width. max_px caps the overview long side at 1568 in this mode."},
         "html_viewport": _schema({k: {"type": "integer", "minimum": 1, "maximum": 2048}
                                   for k in ("width", "height")}, ["width", "height"]),
         "skill_images": {"type": "array", "items": _SKILL_IMAGE, "minItems": 1, "maxItems": 6,
             "description": "With contact_sheet=true, compare installed visual references without placing them. "
             "Use exact {id,path} selectors from skill resources. These tiles come first, followed by optional "
             "ids in order. 2–6 total. For details use tile_crops in this same order."},
         "contact_sheet": {"type": "boolean", "description":
             "Pack 2–6 images total. Optional skill_images come first, followed by ids in order. "
             "Keep shape: and loose:N IDs intact. "
             "Use tile_crops to compare matching details without placing the upload. "
             "Repeat an id only for different tile_crops. "
             "Each tile gives its preview rectangle in sheet pixels. For crop-ready whole shapes, "
             "source_width and source_height give the original size for tile_crops. Estimate positions "
             "relative to the tile, allowing for padding. No crop or skill_image. max_px at least 128."},
         "tile_width": {"type": "integer", "minimum": 1, "description":
             "With tile_crops, preview each crop at this exact width in pixels, preserving aspect ratio. "
             "No enlargement. The sheet including 4px per cell must fit max_px (cap 2048)."},
         "tile_crops": {"type": "array", "items": _CROP_SCHEMA,
             "description": "Only with contact_sheet=true. One source rectangle per tile, skill_images first then ids. "
             "Use each source's own dimensions. Returned tiles[].crop is in source pixels. "
             "When source dimensions are confirmed, crop_margins_px and crop_area_percent describe the "
             "rectangle within the original, not the subject inside it. Optional contrast_against per rectangle returns "
             "contrast_margins_px inside it at 1x, using the same threshold as crop. "
             "source_contrast_box_px gives the contrasting pixels' bounds in original source coordinates "
             "(right and bottom exclusive) and box center, or null if none. "
             "Scaled tiles also report preview_contrast_margins_px in tile pixels on that color. "
             "Transparent areas use each specified paper color. Gutters and unspecified tiles keep the gray background."},
         "crop": _schema({
             "preview_width": {"type": "integer", "minimum": 1, "maximum": 2048, "description":
                 "Exact output width for this crop. Omit max_px. Keep aspect ratio, no enlargement, "
                 "long side at most 2048. Use the full source rectangle to review a whole design."},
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
        'For scripted same-page navigation, keep href="#section" for fallback. Preview can rewrite it '
        'to about:srcdoc#section. Mark these links with data-nav, bind via a[data-nav] and read link.hash '
        'instead of matching raw href. Keep focus and aria-current in sync with the destination.',
        {"html": {"type": "string"}, "name": {"type": "string"}, "x": _POINT, "y": _POINT,
         "width": _POINT, "height": _POINT},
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
         "letter_spacing": _LETTER_SPACING, "line_height": _LINE_HEIGHT, "font_weight": {"type": "integer", "minimum": 1, "maximum": 1000},
         "color": {"type": "string"}, "font": _FONT,
         "align": {"type": "string", "enum": ["left", "center", "right"]}, "frame": _PLACE["frame"]},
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
        "Create an artboard frame (name, width, height). children: shape ids to move inside it.",
        {"name": {"type": "string"}, "width": _POINT, "height": _POINT, "x": _POINT, "y": _POINT,
         "children": _IDS},
        ["width", "height"]),
    "place_image": _tool(
        "Place a new editable copy of an image inside a frame without changing its source. "
        "Supply a canvas shape id, an attached image id (loose:N in this chat only), or skill_image {id, path} from skill(action='read', id, path), which also reports source_width and source_height. "
        "x, y, width and height are frame-local canvas units. Crop uses normalized 0–1 bounds measured "
        "on the original asset, even if the source shape already has a crop. Use 0, 0, 1, 1 for the whole image. "
        "Match the destination aspect ratio to the cropped image. No generation or upload. Returns the new shape id. "
        "When available, crop_width_px and crop_height_px estimate the crop from recorded asset dimensions "
        "(SVG preview only). scale_x and scale_y are canvas units per source pixel. Above 1, inspect detail "
        "at 1:1 before delivery. Enlarging adds no source detail.",
        {"id": {"type": "string", "description": "Canvas image shape id or attached image id such as loose:0. Never a URL."},
         "skill_image": _SKILL_IMAGE,
         "frame": _PLACE["frame"], **_REGION,
         "crop": _schema(
             {edge: {"type": "number", "minimum": 0, "maximum": 1} for edge in ("left", "top", "right", "bottom")},
             ["left", "top", "right", "bottom"],
         )},
        ["frame", "x", "y", "width", "height", "crop"]),
    "export_artboard": _tool(
        "Save one exact-size PNG from a finished non-empty canvas artboard at 1x without a model call. "
        "The required integer width and height must match the existing artboard and the physical PNG pixels. "
        "Optional background=true includes the canvas background. For a protected artboard review, pass "
        "its reviewed_artboard binding. Returns the PNG URL, SHA-256, content revision and editable artboard id.",
        {"id": _ID, "width": {"type": "integer", "minimum": 1}, "height": {"type": "integer", "minimum": 1},
         "background": {"type": "boolean"},
         "reviewed_artboard": _schema({"ask_id": {"type": "string"}, "question_id": {"type": "string"}},
                                     ["ask_id", "question_id"])},
        ["id", "width", "height"], timeout=SLOW_S),
    "update_shapes": _tool(
        "Change shapes: each update has id plus any of x, y (page coordinates), width, height, rotation "
        "(degrees), name (frames), text, font (family), font_size (px), letter_spacing (px), line_height (multiplier) and font_weight (CSS integer, 1 to 1000) "
        "for native editable ca-text shapes, color (hex; text color or shape fill), opacity "
        "(0-1), frame (move into a frame id, or '' for the page). Use get_canvas to find editable "
        "text IDs. A text or font update on another shape type rejects the full batch.",
        {"updates": {"type": "array", "items": _schema({
            "id": _ID, "x": _POINT, "y": _POINT, "width": _POINT, "height": _POINT, "rotation": _POINT,
            "name": {"type": "string"}, "text": {"type": "string"}, "color": {"type": "string"},
            "font": _FONT, "font_size": {"type": "number", "exclusiveMinimum": 0},
            "letter_spacing": _LETTER_SPACING, "line_height": _LINE_HEIGHT, "font_weight": {"type": "integer", "minimum": 1, "maximum": 1000},
            "opacity": _POINT, "frame": {"type": "string"}}, ["id"])}},
        ["updates"]),
    "style_text": _tool(
        "Style an existing editable text layer, keeping its id and copy. "
        "Set one or more of font (family), font_size (px), font_weight (CSS integer, 1 to 1000), letter_spacing (px) and line_height (multiplier). Use the id returned by get_canvas.",
        {"id": _ID, "font": _FONT, "font_size": {"type": "number", "exclusiveMinimum": 0},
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
        "use query to filter by id or name. Continue with the same query and offset=next_offset while has_more. "
        "Read with id or name "
        "(and optional path for a bundled file); resources with the same id or name lists paths and types, "
        "using offset=next_offset for more entries. Read the installed image path for skill_image and source_width/source_height before sizing place_image. Inspect it first with view_canvas(skill_image=...). "
        "Save with name and instructions to store a reusable workflow the "
        "user wants to keep, plus an optional one-line description. To edit an existing skill, save with its id "
        "(several skills can share a name); instructions and description you leave out are kept. "
        "A long read is paged: it returns content plus offset, total_chars, next_offset and has_more. When "
        "has_more is true, call action='read' again with the same id/name and offset=next_offset (same path for "
        "a bundled file) to read the rest; a page is the real text, never a summary, and one page is never the "
        "whole skill. "
        "When a task matches a skill, read it first and follow it.",
        {"action": {"type": "string", "enum": ["list", "read", "resources", "save"]}, "id": {"type": "string"}, "name": {"type": "string"},
         "path": {"type": "string"}, "query": {"type": "string", "description": "Case-insensitive list filter for id or display name."},
         "offset": {"type": "integer", "description": "Use next_offset from the previous page. List/resources count entries; read uses a UTF-16 text offset."},
         "limit": {"type": "integer", "description": "Maximum entries for list/resources (20) or UTF-16 text units for read (3000)."},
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


def verified_artboard_png(url: str, size: tuple[int, int], expected: str | None = None) -> tuple[bytes, str]:
    try:
        data = Path(view_path(url)).read_bytes()
        with Image.open(io.BytesIO(data)) as png:
            matches = png.format == "PNG" and png.size == size
            if matches:
                png.verify()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as e:
        raise ValueError("exported artboard PNG could not be read") from e
    if not matches:
        raise ValueError("saved PNG dimensions do not match the artboard")
    digest = hashlib.sha256(data).hexdigest()
    if expected is not None and expected != digest:
        raise ValueError("saved PNG bytes do not match the rendered artboard")
    return data, digest


async def _export_artboard(args: dict) -> dict:
    from .. import reviewed_artboard
    from ...bot.self_check import _local_export_url, valid_content_revision

    args = dict(args)
    args.pop(reviewed_artboard.BRIDGE, None)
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
    if not valid_content_revision(result["sha256"]):
        raise ValueError("saved PNG bytes do not match the rendered artboard")
    verified_artboard_png(result["url"], size, result["sha256"])
    return result


async def _style_text(args: dict) -> dict:
    fields = ("font", "font_size", "font_weight", "line_height", "letter_spacing")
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
