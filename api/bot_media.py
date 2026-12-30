import base64
import io
import math
import struct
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
# Declared pixels above this are refused before decode. Pillow's global
# MAX_IMAGE_PIXELS is not changed outside the locked planner call.
PLANNER_MAX_PIXELS = 250_000_000
_planner_pixels_lock = threading.Lock()
ATTACH_MAX_COUNT = 12
SHEET_FRAMES = 4
VIDEO_EXT = (".mp4", ".webm", ".mov", ".mkv")
MEDIA_ERRORS = (ValueError, OSError, av.FFmpegError)


def webm_alpha_decoder(container, stream):
    """Native VP8/VP9 decoders discard WebM's separate opacity bitstream."""
    codec = stream.codec_context.name
    vpx = {"vp8": "libvpx", "vp9": "libvpx-vp9"}.get(codec)
    # Explicit demuxer selection reports "matroska" even for WebM.
    formats = container.format.name.split(",")
    if vpx is None or not {"matroska", "webm"}.intersection(formats):
        return None
    # Matroska track flags and stream tags can expose different key casing.
    if not any(k.lower() == "alpha_mode" and v == "1" for k, v in stream.metadata.items()):
        return None
    try:
        decoder = av.CodecContext.create(vpx, "r")
    except (ValueError, LookupError) as exc:
        raise ValueError(f"transparent {codec} playback requires {vpx}") from exc
    decoder.thread_count = 1
    return decoder


# FFmpeg stores the two display axes in native-endian 16.16 fixed point.
# Rotation alone cannot distinguish a front-camera mirror from a half turn.
_UNIT = 1 << 16
_VIDEO_TRANSPOSE = {
    (0, -_UNIT, _UNIT, 0): Image.Transpose.ROTATE_90,
    (-_UNIT, 0, 0, -_UNIT): Image.Transpose.ROTATE_180,
    (0, _UNIT, -_UNIT, 0): Image.Transpose.ROTATE_270,
    (-_UNIT, 0, 0, _UNIT): Image.Transpose.FLIP_LEFT_RIGHT,
    (_UNIT, 0, 0, -_UNIT): Image.Transpose.FLIP_TOP_BOTTOM,
    (0, _UNIT, _UNIT, 0): Image.Transpose.TRANSPOSE,
    (0, -_UNIT, -_UNIT, 0): Image.Transpose.TRANSVERSE,
}


def _display_op(frame: av.VideoFrame, *, strict: bool = False):
    """Read the complete display orientation. Ignore the choice of origin."""
    matrix = getattr(frame, "side_data", {}).get("DISPLAYMATRIX")
    if matrix is None:
        # Compatibility with decoders exposing only the rotation property.
        angle = getattr(frame, "rotation", 0) % 360
        if angle == 0:
            return None
        op = {90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180,
              270: Image.Transpose.ROTATE_270}.get(angle)
        if op is not None:
            return op
    elif matrix.buffer_size == 36:
        a, b, u, c, d, v, _, _, w = struct.unpack("=9i", bytes(matrix))
        if not u and not v and w == 1 << 30:
            axes = a, b, c, d
            if axes == (_UNIT, 0, 0, _UNIT):
                return None
            if axes in _VIDEO_TRANSPOSE:
                return _VIDEO_TRANSPOSE[axes]
    if strict:
        raise ValueError("storyboard requires an orthogonal display matrix")
    return None


def _oriented_frame(frame: av.VideoFrame) -> Image.Image:
    image = frame.to_image()
    op = _display_op(frame)
    # FLIP_LEFT_RIGHT has value zero.
    return image.transpose(op) if op is not None else image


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
                    frames.append((at, _oriented_frame(frame)))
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
        return [(f.time, _oriented_frame(f)) for f in [*tail, *head]], video_duration(container)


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


def _encode_planner(im: Image.Image) -> dict:
    frame = im.convert("RGB")
    frame.thumbnail((PLANNER_LONG_EDGE, PLANNER_LONG_EDGE))
    # Keep provider imports lazy and rotate only the bounded preview.
    from ..bot.ref_orientation import display_pixels

    frame = display_pixels(frame)
    width, height = frame.size
    buf = io.BytesIO()
    frame.save(buf, "JPEG", quality=PLANNER_JPEG_QUALITY)
    raw = buf.getvalue()
    return {"data": base64.b64encode(raw).decode("ascii"), "media_type": "image/jpeg",
            "width": width, "height": height, "jpeg_bytes": len(raw)}


def planner_jpeg(data: bytes, *, paper: str | None = None) -> dict:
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
                        return _encode_planner(im)
                    im.load()
                    # Match view_canvas contact sheets. Resolve color keys before
                    # reduction so hidden RGB cannot bleed into visible edges.
                    frame = im
                    if "A" in im.getbands() or "transparency" in im.info:
                        rgba = im if im.mode == "RGBA" else im.convert("RGBA")
                        frame = Image.new("RGB", im.size, paper or "#e5e5e5")
                        frame.paste(rgba, mask=rgba)
                        # The new matte has no source orientation. As with opaque
                        # inputs, keep EXIF through reduction for display_pixels.
                        if "exif" in im.info:
                            frame.info["exif"] = im.info["exif"]
                    long_edge = max(im.size)
                    if long_edge > PLANNER_LONG_EDGE * 2:
                        factor = max(2, long_edge // (PLANNER_LONG_EDGE * 2))
                        frame = frame.reduce(factor)
                    return _encode_planner(frame)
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
