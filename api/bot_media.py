import base64
import io
import math
import threading
import warnings
from collections import deque
from itertools import groupby, pairwise

import av
from PIL import Image, ImageChops, ImageDraw, ImageStat

from ._common import view_path

_ATTACH_MAX_PX = 1024
_ATTACH_JPEG_QUALITY = 85
# Planner copy only. EL long edge 1568; product floor is that this maximum stay ≥ 768.
# The stored upload and WaveSpeed refs are not passed through this.
PLANNER_LONG_EDGE = 1568
PLANNER_JPEG_QUALITY = 85
# Declared pixels above this are refused before decode. Pillow's global
# MAX_IMAGE_PIXELS is not changed outside the locked planner call.
PLANNER_MAX_PIXELS = 250_000_000
_planner_pixels_lock = threading.Lock()
ATTACH_MAX_COUNT = 12
SHEET_FRAMES = 4
VIDEO_EXT = (".mp4", ".webm", ".mov", ".mkv")
MEDIA_ERRORS = (ValueError, OSError, av.FFmpegError)


def video_duration(container) -> float:
    stream = container.streams.video[0]
    if stream.duration and stream.time_base:
        return float(stream.duration * stream.time_base)
    return container.duration / av.time_base if container.duration else 0.0


def video_frames(path: str, count: int, start: float = 0.0, end: float | None = None) -> tuple[list[tuple[float, Image.Image]], float]:
    with av.open(path) as container:
        stream = container.streams.video[0]
        duration = video_duration(container)
        end = min(end if end is not None else duration, duration)
        start = max(0.0, min(start, end))
        times = [start + (end - start) * (i + 0.5) / count for i in range(count)]
        frames = []
        for at in times:
            container.seek(int(at / stream.time_base), stream=stream)
            for frame in container.decode(stream):
                if frame.time is None or frame.time >= at - 0.05:
                    frames.append((at, frame.to_image()))
                    break
    if not frames:
        raise ValueError("video has no frames")
    return frames, duration


def loop_frames(path: str) -> tuple[list[tuple[float, Image.Image]], float]:
    """Decode short loops through EOF, including delayed frames. Never guess the last PTS."""
    with av.open(path) as container:
        if not container.streams.video:
            raise ValueError("no video stream")
        stream = container.streams.video[0]
        head, tail = [], deque(maxlen=2)
        max_pixels = 4096 * 2160
        if stream.width * stream.height > max_pixels:
            raise ValueError("loop_boundary supports up to 8,847,360 pixels per frame")
        for index, frame in enumerate(container.decode(stream)):
            if index >= 900:
                raise ValueError("loop_boundary supports up to 900 frames")
            if frame.width * frame.height > max_pixels:
                raise ValueError("loop_boundary supports up to 8,847,360 pixels per frame")
            if frame.time is None or frame.is_corrupt:
                raise ValueError("cannot verify loop frame or presentation timestamp")
            if index < 2:
                head.append(frame)
            else:
                tail.append(frame)
        if len(head) < 2:
            raise ValueError("loop_boundary requires at least two frames")
        if not tail:
            tail.append(head.pop())
        return [(f.time, f.to_image()) for f in [*tail, *head]], video_duration(container)


def loop_change(frames: list[tuple[float, Image.Image]]) -> dict | None:
    """Locate a local change at the cut above both neighboring transitions, without grading motion."""
    if len(frames) != 4 or len({im.size for _, im in frames}) != 1:
        return None
    w, h = frames[0][1].size
    if min(w, h) < 8:
        return None
    gray = [im.convert("L") for _, im in frames]
    changes = [ImageChops.difference(a, b) for a, b in zip(gray, gray[1:])]
    largest, region = 0.0, None
    for row in range(8):
        for col in range(8):
            box = (col * w // 8, row * h // 8, (col + 1) * w // 8, (row + 1) * h // 8)
            before, cut, after = [ImageStat.Stat(d.crop(box)).mean[0] for d in changes]
            excess = cut - max(before, after)
            if excess > largest:
                largest = excess
                region = {"box_px": list(box), "source_px": [w, h],
                          "before": round(before, 3), "cut": round(cut, 3), "after": round(after, 3)}
    return region


def contact_sheet(frames: list[tuple[float, Image.Image]], size: int, *, precise: bool = False) -> Image.Image:
    cols = math.ceil(math.sqrt(len(frames)))
    rows = math.ceil(len(frames) / cols)
    cell = size // cols
    w, h = frames[0][1].size
    if precise:
        cell = min(cell, max(1, int(size / rows * w / h)))
    ch = max(1, round(cell * h / w))
    if precise:
        ch = min(ch, size // rows)
    sheet = Image.new("RGB", (cell * cols, ch * rows))
    draw = ImageDraw.Draw(sheet)
    for i, (at, im) in enumerate(frames):
        x, y = (i % cols) * cell, (i // cols) * ch
        sheet.paste(im.convert("RGB").resize((cell, ch)), (x, y))
        label = f"{at:.3f}s" if precise else f"{at:.1f}s"
        width = max(52, math.ceil(draw.textlength(label)) + 8) if precise else 52
        draw.rectangle((x, y, x + width, y + 16), fill="black")
        draw.text((x + 4, y + 2), label, fill="white")
    return sheet


class PlannerPixelOverflow(Exception):
    """The file's declared pixel count is above what the planner copy may decode."""


class ImageUnreadable(Exception):
    """The chat attachment is not a local image file, or its pixels do not decode."""


def _encode_planner(im: Image.Image, source_size: tuple[int, int], *, review_detail: bool = False) -> dict:
    frame = im.convert("RGB")
    frame.thumbnail((PLANNER_LONG_EDGE, PLANNER_LONG_EDGE))
    width, height = frame.size
    buf = io.BytesIO()
    # Adjacent fine strokes of equal luminance can merge under JPEG chroma subsampling.
    frame.save(buf, "JPEG", quality=PLANNER_JPEG_QUALITY, subsampling=0 if review_detail else -1)
    raw = buf.getvalue()
    return {"data": base64.b64encode(raw).decode("ascii"), "media_type": "image/jpeg",
            "width": width, "height": height, "source_size": source_size, "jpeg_bytes": len(raw)}


def similar_marks(rgba: Image.Image, x: int, y: int) -> dict | None:
    """Locate one adjacent high-contrast shape repeat for inspection, without inferring text."""
    def spans(projection):
        start = 0
        for ink, run in groupby(projection):
            end = start + sum(1 for _ in run)
            if ink:
                yield start, end
            start = end

    # Only small 1x detail reads. Blank rows/columns separate bands and marks.
    if rgba.width > 1024 or rgba.height > 512:
        return None
    gray = Image.new("L", rgba.size, 128)
    gray.paste(rgba.convert("L"), mask=rgba.getchannel("A"))
    # Test light and dark ink. A second pass includes antialiased strokes at small sizes.
    inverse = ImageChops.invert(gray)
    for layer, cutoff in ((gray, 230), (inverse, 230), (gray, 160), (inverse, 160)):
        mask = layer.point(lambda p: 255 * (p >= cutoff))
        for top, bottom in spans(mask.getprojection()[1]):
            h = bottom - top
            if not 12 <= h <= 128:
                continue
            row = mask.crop((0, top, mask.width, bottom))
            for (left, end), (right, last) in pairwise(spans(row.getprojection()[0])):
                w = end - left
                if not h / 2 <= w <= h * 1.5 or right - end > h / 2 or abs(last - right - w) > 1:
                    continue
                a = row.crop((left, 0, end, h))
                b = row.crop((right, 0, last, h)).resize(a.size, Image.Resampling.NEAREST)
                # Ignore specks and solid blocks. Compare stroke intersection over union.
                union = ImageChops.lighter(a, b).histogram()[255]
                if (0.1 * w * h <= union <= 0.75 * w * h
                        and ImageChops.darker(a, b).histogram()[255] >= 0.75 * union):
                    return dict(x=x + left, y=y + top, next_x=x + right, width=w, height=h)
    return None


def _flatten_transparency(image: Image.Image, paper: str | None) -> Image.Image:
    # Resolve alpha and color keys before reducing so hidden RGB cannot bleed into visible edges.
    if "A" not in image.getbands() and "transparency" not in image.info:
        return image
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    frame = Image.new("RGB", image.size, paper or "#e5e5e5")
    frame.paste(rgba, mask=rgba)
    return frame


def planner_crop_sheet(
    *crops: bytes, papers: list[str | None] | None = None,
) -> tuple[str, str, list[tuple[int, int]]] | None:
    """Combine two or three validated previews without reducing their planner scale."""
    if not 2 <= len(crops) <= 3 or (papers is not None and len(papers) != len(crops)):
        return None
    frames = []
    for i, raw in enumerate(crops):
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as image:
            frame = _flatten_transparency(image, papers[i] if papers else None)
            if frame is image:
                frame = image.convert("RGB")
            frame.thumbnail((PLANNER_LONG_EDGE, PLANNER_LONG_EDGE))
            frames.append(frame)
    gap = 8
    height = sum(f.height for f in frames) + gap * (len(frames) - 1)
    width = sum(f.width for f in frames) + gap * (len(frames) - 1)
    # Keep existing pair layout. For three tall views, align subjects side by side.
    stack = height <= PLANNER_LONG_EDGE and (len(frames) == 2 or height <= width)
    if stack or width <= PLANNER_LONG_EDGE:
        if stack:
            size, order = (max(f.width for f in frames), height), "top to bottom"
        else:
            size, order = (width, max(f.height for f in frames)), "left to right"
        positions = []
        offset = 0
        for frame in frames:
            positions.append((0, offset) if stack else (offset, 0))
            offset += (frame.height if stack else frame.width) + gap
    elif len(frames) == 3:
        # Keep the call order explicit even when neither straight strip fits.
        a, b, c = frames
        layouts = [
            ("top left, top right, bottom left", (a.width + gap, 0), (0, max(a.height, b.height) + gap)),
            ("top left, bottom left, top right", (0, a.height + gap), (max(a.width, b.width) + gap, 0)),
            ("top, bottom left, bottom right", (0, a.height + gap), (b.width + gap, a.height + gap)),
            ("left, top right, bottom right", (a.width + gap, 0), (a.width + gap, b.height + gap)),
        ]
        fits = []
        for label, (bx, by), (cx, cy) in layouts:
            w = max(a.width, bx + b.width, cx + c.width)
            h = max(a.height, by + b.height, cy + c.height)
            if max(w, h) <= PLANNER_LONG_EDGE:
                fits.append((w * h, (w, h), label, [(0, 0), (bx, by), (cx, cy)]))
        if not fits:
            return None
        _, size, order, positions = min(fits, key=lambda fit: fit[0])
    else:
        return None
    sheet = Image.new("RGB", size, "#303030")
    for frame, position in zip(frames, positions, strict=True):
        sheet.paste(frame, position)
    return order, "data:image/jpeg;base64," + _encode_planner(sheet, sheet.size, review_detail=True)["data"], [f.size for f in frames]


def planner_jpeg(data: bytes, *, review_detail: bool = False, paper: str | None = None) -> dict:
    """Downscale a reference for the planning LLM. Does not touch the caller's bytes.

    Every format may be up to PLANNER_MAX_PIXELS (250MP). A larger declared size,
    a Pillow bomb error past that cap, or a decode MemoryError raises
    PlannerPixelOverflow. JPEG is drafted down before load. Other formats are
    reduced before the 1568px thumbnail. Smaller images are not enlarged. The
    result is JPEG quality 85 so the vision guide's 1024-token cap applies to
    the sent pixels. Corrupt bytes still raise the decoder's own error.
    Image.MAX_IMAGE_PIXELS is restored before this function returns.
    """
    with _planner_pixels_lock:
        previous = Image.MAX_IMAGE_PIXELS
        try:
            # Own cap, only for this call. Pillow errors above twice this value;
            # we refuse anything above the cap from the header before that.
            Image.MAX_IMAGE_PIXELS = PLANNER_MAX_PIXELS
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as im:
                    width, height = im.size
                    if width < 1 or height < 1 or width * height > PLANNER_MAX_PIXELS:
                        raise PlannerPixelOverflow
                    if (im.format or "").upper() == "JPEG":
                        long_edge = max(width, height)
                        if long_edge > PLANNER_LONG_EDGE:
                            scale = PLANNER_LONG_EDGE / long_edge
                            im.draft("RGB", (max(1, round(width * scale)), max(1, round(height * scale))))
                        im.load()
                        return _encode_planner(im, (width, height), review_detail=review_detail)
                    im.load()
                    frame = _flatten_transparency(im, paper)
                    long_edge = max(im.size)
                    if long_edge > PLANNER_LONG_EDGE * 2:
                        factor = max(2, long_edge // (PLANNER_LONG_EDGE * 2))
                        frame = frame.reduce(factor)
                    return _encode_planner(frame, (width, height), review_detail=review_detail)
        except Image.DecompressionBombError:
            raise PlannerPixelOverflow from None
        except MemoryError:
            raise PlannerPixelOverflow from None
        finally:
            Image.MAX_IMAGE_PIXELS = previous


def jpeg(im: Image.Image, max_px: int = _ATTACH_MAX_PX) -> dict:
    im = im.convert("RGB")
    im.thumbnail((max_px, max_px))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=_ATTACH_JPEG_QUALITY)
    return {"data": base64.b64encode(buf.getvalue()).decode("ascii"), "media_type": "image/jpeg"}


def render_attachment(url: str) -> dict:
    """Chat-send thumbnail. Uses the planner decode lock, not a bare Image.open.

    JPEG is drafted down before load. Other formats decode, then thumbnail.
    Declared size above 250MP, a decompression bomb, or MemoryError raises
    PlannerPixelOverflow. A remote URL or bytes that do not decode raise
    ImageUnreadable. Image.MAX_IMAGE_PIXELS is restored before return.
    """
    try:
        path = view_path(url)
    except ValueError as exc:
        # A remote or non-file URL cannot be decoded. A missing local file
        # stays the caller's existing not-found error.
        if str(exc).startswith("not a ComfyUI file URL"):
            raise ImageUnreadable(str(exc)) from exc
        raise
    if path.lower().endswith(VIDEO_EXT):
        return jpeg(contact_sheet(video_frames(path, SHEET_FRAMES)[0], _ATTACH_MAX_PX))
    with open(path, "rb") as handle:
        data = handle.read()
    try:
        planned = planner_jpeg(data)
    except (OSError, SyntaxError, ValueError) as exc:
        raise ImageUnreadable(str(exc)) from exc
    return {"data": planned["data"], "media_type": planned["media_type"]}
