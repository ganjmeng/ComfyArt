import base64
import io
import math
import re
import struct
import threading
import warnings
from collections import deque
from fractions import Fraction

import av
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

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


def frame_has_alpha(frame):
    return frame.format.name == "pal8" or any(c.is_alpha for c in frame.format.components)


def playback_frames(box, video, *, alpha_error=ValueError):
    """Start a new decoder at the current seek position, retaining WebM alpha."""

    decoder = webm_alpha_decoder(box, video)
    if decoder is None:
        return box.decode(video), None

    def frames():
        for packet in box.demux(video):
            for frame in decoder.decode(packet):
                if not frame_has_alpha(frame):
                    raise alpha_error("video clip lost its transparency")
                yield frame

    return frames(), decoder.name


def frame_image(frame, *, preserve_alpha=False) -> Image.Image:
    """Composite standalone previews on black, but keep alpha for layered edits."""
    if not frame_has_alpha(frame):
        return frame.to_image()
    rgba = frame.reformat(format="rgba")
    plane = rgba.planes[0]
    size = (rgba.width, rgba.height)
    layer = Image.frombuffer("RGBA", size, plane, "raw", "RGBA", plane.line_size, 1)
    if preserve_alpha:
        return layer
    image = Image.new("RGB", size)
    image.paste(layer, mask=layer.getchannel("A"))
    return image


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
        raise ValueError("expected an orthogonal video display matrix")
    return None


def display_geometry(stream, frame, *, even=False):
    """Display size in square pixels and the transform to apply before fitting."""
    op = _display_op(frame, strict=True)
    swapped = op in (Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_270,
                     Image.Transpose.TRANSPOSE, Image.Transpose.TRANSVERSE)
    sar = stream.sample_aspect_ratio or 1
    if sar <= 0:
        sar = 1
    # A bad aspect tag must not multiply the size of a provider image without bound.
    if not 0.125 <= sar <= 4:
        raise ValueError("unsupported video pixel aspect ratio")
    unit = 2 if even else 1
    width = max(unit, unit * round(frame.width * sar / unit))
    height = max(unit, unit * round(frame.height / unit))
    size = (height, width) if swapped else (width, height)
    return size, op


def _oriented_frame(stream, frame: av.VideoFrame) -> Image.Image:
    size, op = display_geometry(stream, frame)
    # Correct the aspect without expanding large decoded previews beyond the loop budget.
    pixels = size[0] * size[1]
    limit = max(4096 * 2160, frame.width * frame.height)
    if pixels > limit:
        scale = math.sqrt(limit / pixels)
        size = (max(1, int(size[0] * scale)), max(1, int(size[1] * scale)))
    image = frame_image(frame)
    # FLIP_LEFT_RIGHT has value zero.
    if op is not None:
        image = image.transpose(op)
    return image.resize(size) if size != image.size else image


def _video_tracks(container):
    artwork = av.stream.Disposition.attached_pic | av.stream.Disposition.timed_thumbnails
    return [track for track in container.streams.video if not track.disposition & artwork]


def playback_video(container):
    """Use the sole playback track or the unique declared default, never cover art."""
    videos = _video_tracks(container)
    if not videos:
        raise ValueError("no playable video stream")
    return _playback_track(videos, "video")


def playback_audio(container):
    """Render the declared soundtrack, never an arbitrary alternate mix."""
    tracks = container.streams.audio
    return _playback_track(tracks, "audio") if tracks else None


def _playback_track(tracks, kind: str):
    if len(tracks) == 1:
        return tracks[0]
    defaults = [track for track in tracks if track.disposition & av.stream.Disposition.default]
    if len(defaults) != 1:
        raise ValueError(f"multiple {kind} streams without a unique default")
    return defaults[0]


def video_duration(container) -> float:
    stream = playback_video(container)
    if stream.duration and stream.time_base:
        return float(stream.duration * stream.time_base)
    # FFmpeg's Matroska DURATION tag is a track end timestamp. Even a
    # single video may end well before the soundtrack or subtitles.
    stamp = stream.metadata.get("DURATION", "")
    match = re.fullmatch(r"(\d{1,6}):([0-5]\d):([0-5]\d(?:\.\d{1,9})?)", stamp)
    if match and stream.time_base:
        end = int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3])
        length = end - float((stream.start_time or 0) * stream.time_base)
        if length > 0:
            return length
    if len(_video_tracks(container)) > 1:
        raise ValueError("unknown playback video duration")
    return container.duration / av.time_base if container.duration else 0.0


def video_origin(container, stream):
    """First picture timestamp in stream ticks. Call before seeking."""
    if stream.start_time is not None:
        return stream.start_time
    first = next(container.decode(stream), None)
    if first is None or first.pts is None:
        raise ValueError("missing video start timestamp")
    return first.pts


def video_frames(path: str, count: int, start: float = 0.0, end: float | None = None,
                 *, at_s: list[float] | None = None) -> tuple[list[tuple[float, Image.Image]], float]:
    """Sample the picture displayed at each midpoint or explicit playback time and report its actual relative PTS."""
    if not math.isfinite(start) or (end is not None and not math.isfinite(end)):
        raise ValueError("video sample times must be finite")
    with av.open(path) as container:
        stream = playback_video(container)
        base = stream.time_base
        origin = video_origin(container, stream)
        duration = video_duration(container)
        # Compute midpoints in ticks so a cut exactly on a boundary stays on it.
        stop = stream.duration or Fraction(str(duration)) / base
        if at_s is None:
            if end is not None:
                stop = min(stop, Fraction(str(end)) / base)
            begin = Fraction(str(start)) / base
            if begin < 0 or stop <= begin or count < 1:
                raise ValueError("require a nonempty video interval and positive frame count")
            step = (stop - begin) / count
            ticks = [begin + (2 * i + 1) * step / 2 for i in range(count)]
        else:
            ticks = [Fraction(str(t)) / base for t in at_s]
            if not ticks or ticks[-1] >= stop:
                raise ValueError("at_s must be before the end of the video")
        frames = []
        for i, tick in enumerate(ticks):
            target = origin + int(tick)
            # Reuse the lookahead frame across adjacent samples, including holds.
            if i == 0 or (tick - ticks[i - 1]) * base > 1:
                container.seek(target, stream=stream)
                decoded, _ = playback_frames(container, stream)
                current = None
                following = next(decoded, None)
            while following is not None:
                if following.pts is None:
                    raise ValueError("missing video frame timestamp")
                if following.pts > target:
                    break
                current = following
                following = next(decoded, None)
            if current is None or current.is_corrupt:
                raise ValueError("cannot verify video sample")
            frames.append((float((current.pts - origin) * base), _oriented_frame(stream, current)))
    return frames, duration


def loop_frames(path: str) -> tuple[list[tuple[float, Image.Image]], float]:
    """Decode short loops through EOF, including delayed frames. Never guess the last PTS."""
    with av.open(path) as container:
        stream = playback_video(container)
        head, tail = [], deque(maxlen=2)
        max_pixels = 4096 * 2160
        if stream.codec_context.width * stream.codec_context.height > max_pixels:
            raise ValueError("loop_boundary supports up to 8,847,360 pixels per frame")
        decoded, _ = playback_frames(container, stream)
        for index, frame in enumerate(decoded):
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
        origin = stream.start_time if stream.start_time is not None else head[0].pts
        frames = [(float((f.pts - origin) * stream.time_base), _oriented_frame(stream, f)) for f in [*tail, *head]]
        return frames, video_duration(container)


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


def contact_sheet(frames: list[tuple[float, Image.Image]], size: int, *, precise: bool = False,
                  crop_box: list[int] | None = None) -> Image.Image:
    grid = math.ceil(math.sqrt(len(frames)))
    cols = grid
    # Keep time labels off the artwork, even for a very narrow detail.
    labels = [f"{at:.3f}s" if precise else f"{at:.1f}s" for at, _ in frames]
    font = ImageFont.load_default()
    caption = 20
    label_width = max(math.ceil(font.getlength(label)) for label in labels) + 8
    crop_size = None
    if crop_box is not None:
        crop_size = (crop_box[2] - crop_box[0], crop_box[3] - crop_box[1])
    # Full posters can be just as tall or wide as a detail crop. Use the
    # same native-pixel score, keeping the grid for mixed display sizes.
    if crop_size or all(im.size == frames[0][1].size for _, im in frames):
        width, height = crop_size or frames[0][1].size

        def frame_scale(columns: int) -> float:
            cell_w = size // columns
            cell_h = size // math.ceil(len(frames) / columns) - caption
            if cell_w < label_width or cell_h < 1:
                return 0
            return min(1.0, cell_w / width, cell_h / height)

        cols = max(range(1, len(frames) + 1), key=lambda n: (frame_scale(n), -abs(n - grid)))
    rows = math.ceil(len(frames) / cols)
    max_w, max_h = size // cols, size // rows - caption
    sizes = []
    for _, image in frames:
        w, h = crop_size or image.size
        scale = min(max_w / w, max_h / h)
        sizes.append((max(1, round(w * scale)), max(1, round(h * scale))))
    cell = max(label_width, *(w for w, _ in sizes))
    # Use only spare height for larger timestamps. Keep detail grids pixel-aligned.
    art_h = max(h for _, h in sizes)
    if crop_box is None:
        caption = max(caption, min(32, size // rows - art_h))
    ch = art_h + caption
    sheet = Image.new("RGB", (cell * cols, ch * rows))

    # Measure ink rather than point size. Pillow before 10.1 only has a
    # fixed-size default font, which can still be scaled as a mask.
    try:
        font = ImageFont.load_default(size=36)
    except (TypeError, ImportError, OSError):
        pass
    masks = []
    for label in labels:
        left, top, right, bottom = font.getbbox(label)
        ink = Image.new("L", (right - left, bottom - top))
        ImageDraw.Draw(ink).text((-left, -top), label, fill=255, font=font)
        masks.append(ink.crop(ink.getbbox()))
    factor = min((cell - 8) / max(m.width for m in masks),
                 (caption - 6) / max(m.height for m in masks))
    for i, ((_, im), (w, h), ink) in enumerate(zip(frames, sizes, masks)):
        x, y = (i % cols) * cell, (i // cols) * ch
        # Isolate source pixels before resampling. Keep at most one extra full-size crop.
        if crop_box is not None:
            im = im.crop(crop_box)
        sheet.paste(im.resize((w, h)), (x + (cell - w) // 2, y + (art_h - h) // 2))
        ink = ink.resize((round(ink.width * factor), round(ink.height * factor)), Image.Resampling.LANCZOS)
        sheet.paste("white", (x + 4, y + art_h + (caption - ink.height) // 2), ink)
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
