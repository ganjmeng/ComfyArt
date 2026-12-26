import base64
import io
import math
import threading
import warnings
from collections import deque

import av
from PIL import Image, ImageChops, ImageDraw, ImageStat

from ._common import view_path

_ATTACH_MAX_PX = 1024
_ATTACH_JPEG_QUALITY = 85
# Planner copy only. EL long edge 1568; product floor is that this maximum stay ≥ 768.
# The stored upload and WaveSpeed refs are not passed through this.
PLANNER_LONG_EDGE = 1568
PLANNER_JPEG_QUALITY = 85
_PLANNER_444_MAX_BYTES = 512 * 1024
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


def _planner_srgb(frame: Image.Image, profile: bytes) -> Image.Image:
    # An untagged JPEG is displayed as sRGB. Interpret the source channels
    # before stripping its profile, particularly for print references.
    try:
        from PIL import ImageCms
    except ImportError:
        return frame.convert("RGB")
    try:
        return ImageCms.profileToProfile(
            frame, io.BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB"
        )
    except (ImageCms.PyCMSError, ImportError, OSError, ValueError):
        # An invalid profile or a Pillow build without LittleCMS must not
        # turn otherwise readable artwork into a failed attachment.
        return frame.convert("RGB")


def _encode_planner(im: Image.Image, *, full_chroma: bool = False) -> dict:
    from PIL import ImageOps

    profile = im.info.get("icc_profile")
    # Keep CMYK channels and alpha until the preview is bounded.
    frame = im if profile and im.mode in ("RGB", "CMYK", "RGBA", "L") else im.convert("RGB")
    frame.thumbnail((PLANNER_LONG_EDGE, PLANNER_LONG_EDGE))
    # Match the displayed reference. Rotate only the bounded preview, never
    # allocate a second full-resolution copy just to apply EXIF orientation.
    if frame.getexif().get(274, 1) in range(2, 9):
        frame = ImageOps.exif_transpose(frame)
    if isinstance(profile, bytes) and profile:
        rgb = _planner_srgb(frame, profile)
        if frame.mode == "RGBA":
            background = Image.new("RGB", frame.size, "#e5e5e5")
            background.paste(rgb, mask=frame.getchannel("A"))
            rgb = background
        frame = rgb
    width, height = frame.size
    buf = io.BytesIO()
    frame.save(buf, "JPEG", quality=PLANNER_JPEG_QUALITY, subsampling=0 if full_chroma else -1)
    raw = buf.getvalue()
    return {"data": base64.b64encode(raw).decode("ascii"), "media_type": "image/jpeg",
            "width": width, "height": height, "jpeg_bytes": len(raw)}


def _planner_gray(im: Image.Image) -> Image.Image:
    # A grayscale ICC transform needs L input. Transform a small ramp rather
    # than expanding a large print reference into RGB just to map its tones.
    tones = bytes(range(256))
    profile = im.info.get("icc_profile")
    if isinstance(profile, bytes) and profile:
        ramp = Image.frombytes("L", (256, 1), tones)
        tones = _planner_srgb(ramp, profile).convert("L").tobytes()
    key = im.info.get("transparency")
    if im.mode in ("L", "LA"):
        levels = [229 if n == key else value for n, value in enumerate(tones)]
        frame = im.getchannel("L").point(levels)
        if im.mode == "LA":
            frame = Image.composite(frame, Image.new("L", im.size, 229), im.getchannel("A"))
        frame.info.clear()
        if "exif" in im.info:
            frame.info["exif"] = im.info["exif"]
        return frame
    # Resolve the 16-bit color key before quantizing adjacent opaque shades.
    levels = [229 if n == key else tones[(n + 128) // 257] for n in range(65536)]
    frame = Image.new("L", im.size)
    # The 16-bit lookup needs mode I. Limit that temporary to a strip.
    rows = max(1, 2_000_000 // im.width)
    for y in range(0, im.height, rows):
        strip = im.crop((0, y, im.width, min(im.height, y + rows)))
        frame.paste(strip.convert("I").point(levels, "L"), (0, y))
    if "exif" in im.info:
        frame.info["exif"] = im.info["exif"]
    return frame


def planner_jpeg(data: bytes, *, canvas_preview: bool = False, video_preview: bool = False,
                 contact_sheet: bool = False) -> dict:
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
                    # At listing size a colored stroke may be only one pixel wide.
                    # Keep its chroma at 1:1. Bound the extra bytes by the original
                    # preview area, before any draft decoding or downsampling.
                    full_chroma = (canvas_preview and width * height <= 512 * 512
                                   and max(width, height) <= PLANNER_LONG_EDGE)
                    if (im.format or "").upper() == "JPEG":
                        long_edge = max(width, height)
                        if long_edge > PLANNER_LONG_EDGE:
                            scale = PLANNER_LONG_EDGE / long_edge
                            im.draft("RGB", (max(1, round(width * scale)), max(1, round(height * scale))))
                        im.load()
                        if video_preview:
                            im.info.pop("comment", None)  # Pillow can carry JPEG notes across conversions.
                        # Preserve a motion tool's fine type through the second JPEG encode.
                        # Still normalize the image and drop metadata. Only upgrade
                        # full-chroma inputs when both encodes fit the review allowance.
                        if video_preview and long_edge <= PLANNER_LONG_EDGE and len(data) <= _PLANNER_444_MAX_BYTES:
                            from PIL.JpegImagePlugin import get_sampling

                            if get_sampling(im) == 0:
                                review = _encode_planner(im, full_chroma=True)
                                if review["jpeg_bytes"] <= _PLANNER_444_MAX_BYTES:
                                    return review
                        return _encode_planner(im, full_chroma=full_chroma)
                    im.load()
                    # Match view_canvas contact sheets. Resolve color keys before
                    # reduction so hidden RGB cannot bleed into visible edges.
                    frame = im
                    if im.format == "PNG" and (im.mode in ("I", "I;16")
                                               or (im.mode in ("L", "LA") and im.info.get("icc_profile"))):
                        frame = _planner_gray(im)
                    elif "A" in im.getbands() or "transparency" in im.info:
                        rgba = im if im.mode == "RGBA" else im.convert("RGBA")
                        if rgba.info.get("icc_profile"):
                            # The neutral backdrop belongs to sRGB, not the source profile.
                            frame = rgba
                        else:
                            frame = Image.new("RGB", im.size, "#e5e5e5")
                            frame.paste(rgba, mask=rgba)
                            if "exif" in im.info:
                                frame.info["exif"] = im.info["exif"]
                    long_edge = max(im.size)
                    if long_edge > PLANNER_LONG_EDGE * 2:
                        factor = max(2, long_edge // (PLANNER_LONG_EDGE * 2))
                        # reduce() cannot average palette indices or bilevel samples.
                        if frame.mode in ("P", "1"):
                            frame = frame.convert("L" if frame.mode == "1" else "RGB")
                        frame = frame.reduce(factor)
                    # A grid can exceed the single-thumbnail area even though its
                    # tiles still contain one-pixel type. Limit the extra bytes.
                    if (canvas_preview and contact_sheet and im.format == "PNG"
                            and not full_chroma and long_edge <= PLANNER_LONG_EDGE):
                        review = _encode_planner(frame, full_chroma=True)
                        if review["jpeg_bytes"] <= _PLANNER_444_MAX_BYTES:
                            return review
                    return _encode_planner(frame, full_chroma=full_chroma)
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
