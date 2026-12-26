import base64
import io
import math
import re
import struct
import threading
import warnings
from bisect import bisect_right
from collections import deque
from contextlib import contextmanager
from fractions import Fraction
from statistics import median

import av
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat

from ._common import view_path

_ATTACH_MAX_PX = 1024
_ATTACH_JPEG_QUALITY = 85
_REVIEW_444_MAX_BYTES = 512 * 1024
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


def _display_op(frame: av.VideoFrame):
    matrix = frame.side_data.get("DISPLAYMATRIX")
    if matrix is None or matrix.buffer_size != 36:
        return None
    # Apply only lossless orthogonal orientations, independent of origin.
    a, b, u, c, d, v, _, _, w = struct.unpack("=9i", bytes(matrix))
    if u or v or w != 1 << 30:
        return None
    return _VIDEO_TRANSPOSE.get((a, b, c, d))


def _video_alpha(frame: av.VideoFrame) -> bool:
    return frame.format.has_palette or any(c.is_alpha for c in frame.format.components)


def _display_frame(frame: av.VideoFrame, stream: av.VideoStream, *, matte=None, metadata=None) -> Image.Image:
    # Match the browser's natural video size before applying the display matrix.
    # Non-square samples expand one axis, rounded to the nearest whole display pixel.
    width, height = frame.width, frame.height
    sar = stream.sample_aspect_ratio
    if sar and sar > 0 and sar != 1:
        if sar > 1:
            width = int(width * sar + Fraction(1, 2))
        else:
            height = int(height / sar + Fraction(1, 2))
        # Metadata alone must not cause an unbounded allocation.
        if width * height > 4096 * 2160 or max(width, height) > 16384:
            raise ValueError("video pixel aspect ratio exceeds the preview size limit")

    if _video_alpha(frame):
        # to_image() discards alpha. Composite before scaling so invisible RGB
        # cannot tint the edge of a moving mark or trigger a false flash.
        color = matte or "#e5e5e5"
        rgba = frame.reformat(format="rgba")
        plane = rgba.planes[0]
        source = Image.frombuffer("RGBA", (frame.width, frame.height), plane, "raw", "RGBA", plane.line_size, 1)
        image = Image.new("RGB", source.size, color)
        image.paste(source, mask=source.getchannel("A"))
        if image.size != (width, height):
            image = image.resize((width, height), Image.Resampling.BICUBIC)
        if metadata is not None:
            metadata["preview_matte"] = color
    elif matte is not None:
        raise ValueError("matte requires video frames decoded with alpha or an animated image")
    elif (width, height) != (frame.width, frame.height):
        image = frame.to_image(width=width, height=height, interpolation="BICUBIC")
    else:
        image = frame.to_image()
    op = _display_op(frame)
    return image.transpose(op) if op is not None else image


def video_duration(container, origin: int, *, last=None, metadata: dict | None = None) -> float:
    stream = container.streams.video[0]
    if stream.duration and stream.time_base:
        return float(stream.duration * stream.time_base)
    fallback = container.duration / av.time_base if container.duration else 0.0

    def estimate():
        if metadata is not None:
            metadata["duration_estimated"] = True
        return fallback

    if not origin and not container.streams.audio:
        return estimate()
    # A soundtrack may outlast the picture even at zero origin. Prefer the
    # last video timestamp, reusing the decoded tail for short-clip reviews.
    if last is None and fallback:
        try:
            container.seek(origin + int(fallback / stream.time_base) - 1, stream=stream)
            # Bound the tail probe and compare presentation order, not decode order.
            for index, packet in enumerate(container.demux(stream)):
                if index >= 4096:
                    return estimate()
                if packet.pts is not None and (last is None or packet.pts > last.pts):
                    last = packet
        except av.FFmpegError:
            return estimate()
    if last is not None and last.pts >= origin and (getattr(last, "duration", None) or 0) > 0:
        return float((last.pts + last.duration - origin) * stream.time_base)
    return estimate()


def _sample_ticks(stop, base, count, start, end, at_s):
    if at_s is not None:
        ticks = [Fraction(str(t)) / base for t in at_s]
        if ticks[-1] >= stop:
            raise ValueError("at_s must be before the end of the video")
    else:
        # Form midpoints in ticks so an exact frame boundary stays on that frame.
        begin = Fraction(str(start)) / base
        if begin >= stop:
            raise ValueError(f"start must precede the media end ({float(stop * base)} s)")
        if end is not None:
            stop = min(stop, Fraction(str(end)) / base)
        if begin < 0 or stop <= begin:
            raise ValueError("require 0 <= start < end")
        step = Fraction(stop - begin, count)
        ticks = [begin + (2 * i + 1) * step / 2 for i in range(count)]
    return ticks


@contextmanager
def _open_video(path, metadata):
    with av.open(path) as container:
        if not container.streams.video:
            raise ValueError("no video stream")
        if metadata is not None:
            metadata["audio_streams"] = len(container.streams.audio)
            if container.streams.audio and container.duration and container.duration > 0:
                metadata["container_duration_s"] = round(container.duration / av.time_base, 3)
        yield container, container.streams.video[0]


def _decode_video(container, stream):
    # Native VP8/VP9 decoders discard WebM's separate alpha bitstream.
    # A seek starts a fresh iterator and therefore a fresh decoder. PyAV's
    # final demux packet drains delayed frames, just like container.decode.
    codec = stream.codec_context.name
    vpx = {"vp8": "libvpx", "vp9": "libvpx-vp9"}.get(codec)
    if vpx is None or stream.metadata.get("alpha_mode") != "1" or "webm" not in container.format.name:
        yield from container.decode(stream)
        return
    try:
        decoder = av.CodecContext.create(vpx, "r")
    except ValueError as exc:
        raise ValueError(f"transparent {codec} preview requires {vpx}") from exc
    for packet in container.demux(stream):
        yield from decoder.decode(packet)


def video_frames(path: str, count: int, start: float = 0.0, end: float | None = None, *,
                 at_s: list[float] | None = None, matte: str | None = None,
                 metadata: dict | None = None) -> tuple[list[tuple[float, Image.Image]], float]:
    """Sample displayed frames at elapsed seconds or evenly spaced midpoints, labelled by relative PTS."""
    if not math.isfinite(start) or (end is not None and not math.isfinite(end)):
        raise ValueError("video sample times must be finite")
    with _open_video(path, metadata) as (container, stream):
        base = stream.time_base
        origin = stream.start_time
        if origin is None:
            first = next(_decode_video(container, stream), None)
            if first is None or first.pts is None:
                raise ValueError("missing video start timestamp")
            origin = first.pts
        duration = video_duration(container, origin, metadata=metadata)
        stop = stream.duration or Fraction(str(duration)) / base
        ticks = _sample_ticks(stop, base, count, start, end, at_s)
        frames = []
        for i, tick in enumerate(ticks):
            target = origin + int(tick)
            # Decode nearby samples together, but still seek across long gaps.
            if i == 0 or (tick - ticks[i - 1]) * base > 1:
                container.seek(target, stream=stream)
                decoded = _decode_video(container, stream)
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
            image = _display_frame(current, stream, matte=matte, metadata=metadata)
            frames.append((float((current.pts - origin) * base), image))
    return frames, duration


def _short_frames(container, stream, mode):
    max_pixels = 4096 * 2160
    codec = stream.codec_context
    if codec.width * codec.height > max_pixels:
        raise ValueError(f"{mode} supports up to 8,847,360 pixels per frame")
    for index, frame in enumerate(_decode_video(container, stream)):
        if index >= 900:
            raise ValueError(f"{mode} supports up to 900 frames")
        if frame.width * frame.height > max_pixels:
            raise ValueError(f"{mode} supports up to 8,847,360 pixels per frame")
        if frame.pts is None or frame.is_corrupt:
            raise ValueError(f"cannot verify {mode} frame or presentation timestamp")
        yield frame


def _reversal_grid(left, center, right, *, held=None):
    """Per channel, discount change that persists between the outer frames."""
    enter = ImageChops.difference(left, center)
    leave = ImageChops.difference(center, right)
    drift = ImageChops.difference(left, right)
    pulse = ImageChops.subtract(ImageChops.darker(enter, leave), drift)
    if held is not None:
        # Require A B | B A at the same pixel before pooling. Otherwise a
        # moving background can outweigh the text that actually switched back.
        mismatch = ImageChops.lighter(drift, ImageChops.difference(center, held))
        changed = mismatch.convert("L", (1, 1, 1, 0)).point(_NONZERO)
        pulse.paste(0, (0, 0, *pulse.size), changed)
    return pulse.resize((8, 8), Image.Resampling.BOX)


def _reversal(left, center, right, *, held=None):
    grid = _reversal_grid(left, center, right, held=held)
    return max((max(grid.getpixel((x, y))), x, y) for y in range(8) for x in range(8))


def _transient_preview(image, scan_box):
    if scan_box is not None:
        left, top, right, bottom = scan_box
        if not (0 <= left <= right - 8 and 0 <= top <= bottom - 8
                and right <= image.width and bottom <= image.height):
            raise ValueError("scan_crop requires a crop of at least 8x8 inside the displayed frame")
        image = image.crop(scan_box)
    return image.resize((128, 128), Image.Resampling.BOX)


_NONZERO = bytes([0] + [255] * 255)


class _PreviewRuns:
    """Track holds and reversals with at most one extra 128x128 scan preview."""

    def __init__(self):
        self.length = self.longest = 0
        self.first = self.last = self.duration = 0
        self.best = self.timed = self.initial = None
        self.before = self.held = None
        self.steps = []
        self.cells = {}
        self.index = 0

    def _timing(self, end_s):
        stop = self.last if end_s is None else end_s
        timing = {"frames": self.length, "first_s": float(self.first), "last_s": float(self.last),
                  "duration_ms": round(float((stop - self.first) * 1000), 3), "lower_bound": end_s is None}
        if stop > self.first:
            timing["at_s"] = float((self.first + stop) / 2)
        return timing

    def _close_run(self, end_s):
        # The next distinct frame ends a run. At EOF an unverified track
        # end leaves only the last frame start as a lower bound.
        if self.length < 2 or self.first < 0:
            return
        stop = self.last if end_s is None else end_s
        if stop - self.first > self.duration:
            self.duration = stop - self.first
            self.timed = self._timing(end_s)

    def report(self, end_s=None):
        self._close_run(end_s)
        fields = {"repeated_preview": self.best} if self.best else {}
        # Stable sort keeps the earliest change on ties. Rank by magnitude,
        # then return the selected destinations in playback order for at_s.
        ranked = sorted(self.steps, key=lambda item: item[0], reverse=True)
        if ranked and ranked[0][0]:
            peak, before, after = ranked[0]
            at = [float((before + after) / 2), math.nextafter(float(after), math.inf)]
            p95 = ranked[-math.ceil(.95 * len(ranked))][0]
            fields["peak_step"] = {"at_s": at, "rgb_mae": round(peak, 5), "p95": round(p95, 5)}
            strongest = sorted((item for item in ranked[:8] if item[0]), key=lambda item: item[2])
            if len(strongest) > 1:
                fields["strongest_steps"] = {
                    "at_s": [math.nextafter(float(t), math.inf) for _, _, t in strongest],
                    "rgb_mae": [round(score, 5) for score, _, _ in strongest],
                }
        if self.timed:
            fields["repeated_preview_by_time"] = self.timed
        # A brief end card can be a single frame, or shorter than an earlier pause.
        if self.length and self.first >= 0:
            fields["final_preview"] = self._timing(end_s)
            if self.length == self.index:  # Entire scan stayed still.
                fields["initial_preview"] = fields["final_preview"].copy()
        if self.initial:
            fields["initial_preview"] = self.initial
        return fields

    def _changed(self, previous, current, start_s):
        # Compare RGB, not frame metadata. At 16x16 even one changed pixel
        # gives a nonzero rounded mean after thresholding (255 / 256).
        delta = ImageChops.difference(previous, current)
        changed = delta.getbbox()
        # A jump can persist instead of reversing. Reuse the RGB delta, counting
        # still intervals too. Keep only scores and times, never extra images.
        if self.last >= 0:
            step = sum(ImageStat.Stat(delta).sum) / (3 * delta.width * delta.height) if changed else 0.0
            self.steps.append((step, self.last, start_s))
        if not changed:
            return False
        mask = delta.convert("L", (1, 1, 1, 0)).point(_NONZERO).reduce(16).point(_NONZERO)
        # Each cell remembers its own last distinct neighbor. An animated
        # background must not reset a held price or label elsewhere.
        scores = None
        for i, changed in enumerate(mask.tobytes()):
            if not changed:
                continue
            last = self.cells.get(i)
            self.cells[i] = self.index, self.last, start_s
            if last is None or self.index - last[0] < 2:
                continue
            first_index, before_s, first_s = last
            if scores is None:
                scores = _reversal_grid(self.before, previous, current)
            x, y = i % 8, i // 8
            score = max(scores.getpixel((x, y)))
            if before_s >= 0 and score and (self.held is None or score > self.held[0]):
                self.held = score, x, y, {
                    "frames": self.index - first_index,
                    "duration_ms": round(float((start_s - first_s) * 1000), 3),
                    "at_s": [float((before_s + first_s) / 2), float((first_s + start_s) / 2),
                             math.nextafter(float(start_s), math.inf)],
                }
        if self.before is None:
            self.before = previous.copy()
        else:
            self.before.paste(previous, mask=mask.resize(previous.size, Image.Resampling.NEAREST))
        return True

    def observe(self, previews, start_s):
        self.index += 1
        if len(previews) < 2 or self._changed(previews[-2], previews[-1], start_s):
            if self.length and self.length == self.index - 1 and self.first >= 0:
                self.initial = self._timing(start_s)
            self._close_run(start_s)
            self.length, self.first = 1, start_s
        else:
            self.length += 1
        self.last = start_s
        if self.length < 2:
            return
        if self.length > self.longest:
            self.longest = self.length
            self.best = {"frames": self.length, "first_s": float(self.first), "last_s": float(start_s)}


def transient_frames(path: str, *, scan_box=None, matte: str | None = None, metadata: dict | None = None):
    """Rank interior frames only. Keep one window and the best triplet, never the full clip."""
    with _open_video(path, metadata) as (container, stream):
        window, previews = deque(maxlen=3), deque(maxlen=3)
        runs = _PreviewRuns()
        best = None
        for count, frame in enumerate(_short_frames(container, stream, "transient"), 1):
            geometry = frame.width, frame.height, _display_op(frame)
            if count == 1:
                origin = stream.start_time if stream.start_time is not None else frame.pts
                size = geometry
            elif frame.pts <= window[-1].pts or geometry != size:
                raise ValueError("transient requires increasing timestamps and fixed frame geometry")
            window.append(frame)
            # Normalize cells before comparing. Keep the three originals for full-size review.
            if scan_box is not None or _video_alpha(frame):
                # Match the visible crop after pixel aspect and orientation corrections.
                image = _display_frame(frame, stream, matte=matte, metadata=metadata)
                previews.append(_transient_preview(image, scan_box))
            else:
                sample = frame.to_image(width=128, height=128, interpolation="AREA")
                op = geometry[2]
                previews.append(sample.transpose(op) if op is not None else sample)
            runs.observe(previews, (frame.pts - origin) * stream.time_base)
            if count >= 3:
                score, x, y = _reversal(*previews)
                if best is None or score > best[0]:
                    best = score, x, y, list(window)
        if best is None:
            raise ValueError("transient requires at least three frames")
        score, x, y, chosen = best
        frames = [(float((f.pts - origin) * stream.time_base),
                   _display_frame(f, stream, matte=matte, metadata=metadata)) for f in chosen]
        # Never extend the picture to an audio tail or a container estimate.
        # Require the final decoded interval to agree with the video track.
        end_s = None
        delay = getattr(frame, "duration", None)
        if (delay and delay > 0 and frame.time_base == stream.time_base
                and frame.pts - origin + delay == stream.duration):
            end_s = stream.duration * stream.time_base
        report = _transient_report(count, frames[1][1].size, score, x, y, scan_box, runs, end_s)
        return frames, video_duration(container, origin, last=frame, metadata=metadata), report


def _transient_report(count, size, score, x, y, scan_box, runs, end_s=None):
    left, top, right, bottom = scan_box or (0, 0, *size)
    w, h = right - left, bottom - top
    if min(w, h) < 8:
        raise ValueError("transient requires a fixed display size of at least 8x8")

    def box(col, row):
        return [left + col * w // 8, top + row * h // 8, left + (col + 1) * w // 8, top + (row + 1) * h // 8]

    report = {"frames_scanned": count, "score": score, "box_px": box(x, y) if score else None}
    report.update(runs.report(end_s))
    if runs.held:
        strength, col, row, hold = runs.held
        report["held_reversal"] = {**hold, "score": strength, "box_px": box(col, row)}
    if scan_box is not None:
        report["scan_px"] = scan_box
    return report


def loop_frames(path: str) -> tuple[list[tuple[float, Image.Image]], float]:
    frames, duration, _ = loop_review(path)
    return frames, duration


def _longest_hold(edges_ms, *, includes_last: bool) -> dict:
    """Return a seek point inside the first longest measured interval, not on a rounded edge."""
    holds = [end - start for start, end in zip(edges_ms, edges_ms[1:])]
    if edges_ms[0] < 0 or min(holds) <= 0:
        return {}  # Ambiguous presentation order. Keep the boundary previews.
    index = holds.index(max(holds))
    return {"longest_hold": {
        "at_s": float((edges_ms[index] + edges_ms[index + 1]) / 2000),
        "duration_ms": round(float(holds[index]), 3),
        "median_ms": round(float(median(holds)), 3),
        "intervals": len(holds),
        "includes_last": includes_last,
    }}


def loop_review(path: str, *, matte: str | None = None,
                metadata: dict | None = None) -> tuple[list[tuple[float, Image.Image]], float, dict]:
    """Decode short loops through EOF, including delayed frames. Never guess the last PTS."""
    with _open_video(path, metadata) as (container, stream):
        head, tail = [], deque(maxlen=2)
        timestamps = []
        for index, frame in enumerate(_short_frames(container, stream, "loop_boundary")):
            timestamps.append(frame.pts)
            if index < 2:
                head.append(frame)
            else:
                tail.append(frame)
        if len(head) < 2:
            raise ValueError("loop_boundary requires at least two frames")
        origin = stream.start_time if stream.start_time is not None else head[0].pts
        duration = video_duration(container, origin, last=tail[-1] if tail else head[-1], metadata=metadata)
        if not tail:
            tail.append(head.pop())
        # An audio tail or a container estimate is not a reliable end for the last frame.
        edges = [(pts - origin) * stream.time_base * 1000 for pts in timestamps]
        frames = [(float((f.pts - origin) * stream.time_base),
                   _display_frame(f, stream, matte=matte, metadata=metadata)) for f in [*tail, *head]]
        return frames, duration, _longest_hold(edges, includes_last=False)


def _animation_matte(matte):
    if not isinstance(matte, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", matte):
        raise ValueError("matte must be a solid #RRGGBB color")
    return matte.lower()


def animated_image(path: str, *, boundary=False, transient=False, scan_box=None, count=8,
                   start=0.0, end=None, at_s=None, matte="#e5e5e5"):
    """Inspect one playback cycle. Dispatch by signature, including APNG stored as .png."""
    matte = _animation_matte(matte)
    with _open_animation(path) as im:
        if im is None:
            return None
        return _image_cycle(im, boundary, transient, count, start, end, at_s, scan_box, matte)


def motion_preview(url: str) -> bool:
    """Choose a review tool for a placed local file without sampling the whole clip."""
    if not isinstance(url, str) or not url.startswith("/api/view?"):
        return False
    try:
        path = view_path(url)
        if path.lower().endswith(VIDEO_EXT):
            return True
        with _open_animation(path) as im:
            return im is not None
    except Exception:
        # Preview advice is optional. A missing or unreadable file must not fail a completed job.
        return False


@contextmanager
def _open_animation(path):
    with open(path, "rb") as source:
        header = source.read(30)
        if header.startswith((b"GIF87a", b"GIF89a")):
            fmt = "GIF"
        elif header.startswith(b"\x89PNG\r\n\x1a\n"):
            fmt = "PNG"
        elif (len(header) == 30 and header[:4] == b"RIFF" and header[8:16] == b"WEBPVP8X"
              and header[20] & 2):
            fmt = "WEBP"
        else:
            yield None
            return
        if source.seek(0, 2) > 64 * 1024 * 1024:
            raise ValueError("animated image exceeds 64 MiB")
        source.seek(0)
        decoder = source
        if fmt == "WEBP":
            # Pillow allocates WebP's canvas at open. Opaque subframes can leave
            # transparent margins without VP8X's alpha flag. Change only a copy.
            width = 1 + int.from_bytes(header[24:27], "little")
            height = 1 + int.from_bytes(header[27:30], "little")
            if width * height > 4096 * 2160:
                raise ValueError("animated WebP exceeds 8,847,360 pixels")
            if not (header[20] & 0x10):
                decoder = io.BytesIO(source.read())
                decoder.seek(20)
                decoder.write(bytes([header[20] | 0x10]))
                decoder.seek(0)
        try:
            with Image.open(decoder, formats=[fmt]) as im:
                if im.width * im.height > 4096 * 2160:
                    raise ValueError("animated image exceeds 8,847,360 pixels")
                if fmt == "WEBP" and im.size != (width, height):
                    raise ValueError("inconsistent WebP canvas")
                yield im if im.is_animated else None
        except (EOFError, OSError, SyntaxError) as exc:
            raise ValueError(f"cannot decode animated {fmt}") from exc


def preview_transform(profile, mode):
    """Share the sRGB conversion across thumbnails and all frames of a review."""
    if not profile:
        return None
    try:
        from PIL import ImageCms
    except ImportError:
        return None
    try:
        target = "RGBA" if mode == "RGBA" else "RGB"
        return ImageCms.buildTransform(io.BytesIO(profile), ImageCms.createProfile("sRGB"), mode, target)
    except (ImageCms.PyCMSError, OSError, ValueError, TypeError):
        return None


def _animation_preview(im, matte):
    profile = im.info.get("icc_profile")
    transform = preview_transform(profile, "RGBA")

    # Keep seek, disposal and poster clearing in encoded coordinates. Apply EXIF
    # only to completed frames, before scanning or cropping in display pixels.
    oriented = im.format in ("PNG", "WEBP") and im.getexif().get(274, 1) in range(2, 9)

    # Transform before compositing. The matte is already sRGB and must not be
    # converted with the artwork. Never recolor Pillow's inter-frame canvas.
    def visible(source=im):
        if oriented:
            source = ImageOps.exif_transpose(source)
        if transform is None and source.mode == "RGB" and "transparency" not in source.info:
            return source if oriented else source.copy()
        rgba = source if source.mode == "RGBA" else source.convert("RGBA")
        if transform is not None:
            rgba = transform.apply(rgba)
        frame = Image.new("RGB", source.size, matte)
        frame.paste(rgba, mask=rgba.getchannel("A"))
        return frame

    animation = {"preview_matte": matte}
    if profile:
        animation["preview_icc"] = "converted_to_srgb" if transform is not None else "unapplied"
    if im.format == "PNG" and im.info.get("default_image"):
        animation["has_fallback_poster"] = True
    return visible, animation


def animation_poster(path: str, matte="#e5e5e5"):
    """Decode the still shown by non-animating readers, outside the playback clock."""
    matte = _animation_matte(matte)
    with _open_animation(path) as im:
        if im is None or im.format != "PNG" or not im.info.get("default_image"):
            raise ValueError("poster_only requires an APNG with a separate fallback poster")
        im.load()
        visible, metadata = _animation_preview(im, matte)
        return visible(), metadata


def _image_cycle(im, boundary, transient, count, start, end, at_s, scan_box, matte):
    visible, animation = _animation_preview(im, matte)
    # GIF counts repeats after the first play. APNG and WebP count total plays.
    # A GIF without a loop extension plays once. Explicit zero means forever.
    plays = im.info.get("loop")
    gif = im.format == "GIF"
    if gif:
        if plays is None:
            plays = 1
        elif plays:
            plays += 1

    repeats = isinstance(plays, int) and (plays == 0 or plays > 1)
    # The optional APNG fallback poster has no place on the playback clock.
    first = int("has_fallback_poster" in animation)
    size = im.size

    apng = im.format == "PNG"
    # Pillow may lose the PNG palette on rewind. Indices also cannot represent
    # mixed colors or a transparent disposal if index zero is opaque.
    palette = im.getpalette() if apng and im.mode == "P" else None

    canvas = Image.new("RGBA", size) if apng else None
    if canvas is not None:
        canvas.getexif()[274] = im.getexif().get(274, 1)

    def decode(indices, compose=True):
        if canvas is not None and compose:
            canvas.paste(0, (0, 0, *size))
        for i in indices:
            if gif and i > 0:
                # Pillow inherits the last nonzero disposal when a GIF frame
                # specifies none. Reset only the default for the next patch.
                # The preceding frame's restore buffer is already prepared.
                im.disposal_method = 0
            try:
                im.seek(first + i)
            except EOFError:
                break
            if i == 900 or im.size != size:
                raise ValueError("animated image requires 2-900 frames and a consistent canvas")
            if apng:
                # Decode source pixels only. Blend once in color space, never
                # by palette index or with the separate fallback poster.
                im.blend_op = 0
            im.load()
            if canvas is None or not compose:
                yield i, im
                continue
            box = im.dispose_extent
            patch = im.crop(box)
            if palette is not None:
                patch.putpalette(palette)
            disposal = im.info.get("disposal")
            previous = canvas.crop(box) if disposal == 2 else None
            if patch.mode != "RGBA":
                patch = patch.convert("RGBA")
            if im.info.get("blend") == 1:
                canvas.alpha_composite(patch, dest=box[:2])
            else:
                canvas.paste(patch, box)
            del patch
            yield i, canvas
            if previous is not None:
                canvas.paste(previous, box)
            elif disposal == 1:
                canvas.paste(0, box)

    # Store times, not a decoded movie. Only the flash detector needs thumbnails.
    starts, elapsed = [], 0
    previews = deque(maxlen=3)
    runs = _PreviewRuns()
    best = None
    # GIF.n_frames scans the entire file. Stop on the first excess frame instead.
    opening = None
    for index, frame in decode(range(901), compose=transient):
        starts.append(elapsed)
        delay = im.info.get("duration", 0)
        # Chromium displays delays up to 10ms for 100ms. APNG also allows fractional ms.
        if delay <= 10:
            elapsed += 100
        elif apng:
            # fcTL stores seconds with a uint16 denominator. Recover that ratio
            # from Pillow's float milliseconds before summing (e.g. 3/30 = 0.1 s).
            elapsed += (Fraction(delay) / 1000).limit_denominator(65535) * 1000
        else:
            elapsed += Fraction(str(delay))
        if transient:
            previews.append(_transient_preview(visible(frame), scan_box))
            if index == 0 and repeats:
                opening = previews[-1]
            runs.observe(previews, Fraction(starts[-1], 1000))
            if len(previews) == 3:
                score, x, y = _reversal(*previews)
                if best is None or score > best[0]:
                    best = score, x, y, index
    n = len(starts)
    if n < 2 or (im.format != "GIF" and n != im.n_frames - first):
        raise ValueError("incomplete animated image cycle")
    candidate = None
    if transient:
        if best is None:
            raise ValueError("transient requires at least three frames")
        score, x, y, last = best
        indices = [last - 2, last - 1, last]
    elif boundary:
        split = min(2, n - 1)
        indices = [*range(max(split, n - 2), n), *range(split)]
    else:
        ticks = _sample_ticks(elapsed, Fraction(1, 1000), count, start, end, at_s)
        indices = [bisect_right(starts, tick) - 1 for tick in ticks]
    # Decode selected frames in order, even for a loop seam or repeated times.
    selected = {}
    wanted = set(indices)
    # Handle every intermediate GIF/APNG disposal, even for a single late sample.
    for i, frame in decode(range(max(wanted) + 1) if gif or apng else sorted(wanted)):
        if i in wanted:
            selected[i] = visible(frame)
    if len(selected) != len(wanted):
        raise ValueError("incomplete animated image cycle")
    frames = [(float(starts[i] / 1000), selected[i]) for i in indices]
    if transient:
        candidate = _transient_report(n, frames[0][1].size, score, x, y, scan_box,
                                      runs, Fraction(elapsed, 1000))
        # Sum actual display intervals, not the rounded reports. Never
        # double-count an unchanged crop or extend a single play.
        if opening is not None and runs.length < n and opening.tobytes() == previews[-1].tobytes():
            first_change = starts[candidate["initial_preview"]["frames"]]
            held = elapsed - starts[n - runs.length] + first_change
            candidate["seam_preview_ms"] = round(float(held), 3)
    animation["cycle_frames"] = n
    if isinstance(plays, int):
        animation["play_count"] = plays
    if boundary:
        # Use the same display clock as sampling, including short-delay corrections.
        animation.update(_longest_hold([*starts, elapsed], includes_last=True))
        animation["seam_timing_ms"] = {
            "first": round(float(starts[1]), 3),
            "last": round(float(elapsed - starts[-1]), 3),
            "median": animation["longest_hold"]["median_ms"],
        }
        # Adjacent endpoint holds join across a repeat. Compare the full displayed
        # composites before any requested crop or contact-sheet compression.
        if repeats:
            cut = len(frames) // 2
            last, first_frame = frames[cut - 1][1], frames[cut][1]
            # Bound temporary RGB comparisons even on a 4K canvas.
            w, h = last.size
            tiles = ((x, y, min(x + 512, w), min(y + 512, h))
                     for y in range(0, h, 512) for x in range(0, w, 512))
            if all(last.crop(box).tobytes() == first_frame.crop(box).tobytes() for box in tiles):
                animation["seam_hold_min_ms"] = math.floor((elapsed - starts[-1] + starts[1]) * 1000) / 1000
    return frames, float(elapsed / 1000), candidate, animation


def _loop_cell(area, col, row):
    """Map the scan grid to display coordinates without copying all four frames."""
    left, top, right, bottom = area
    w, h = right - left, bottom - top
    return [left + col * w // 8, top + row * h // 8,
            left + (col + 1) * w // 8, top + (row + 1) * h // 8]


def loop_reversals(frames: list[tuple[float, Image.Image]], *, scan_box=None) -> dict:
    """Check the two frames skipped by the interior scan, assuming cyclic playback."""
    if len(frames) != 4 or len({im.size for _, im in frames}) != 1:
        return {}
    area = scan_box or (0, 0, *frames[0][1].size)
    if min(area[2] - area[0], area[3] - area[1]) < 8:
        return {}
    # A flash changes both sides equally, so cut - max(before, after) can be zero.
    # Boundary order is penultimate, last, first, second. No further decoding.
    previews = [_transient_preview(im, scan_box).convert("RGB") for _, im in frames]
    last = _reversal(*previews[:3])
    first = _reversal(*previews[1:])
    edge, (score, x, y) = ("first", first) if first[0] > last[0] else ("last", last)

    def region(strength, col, row):
        return {"score": strength, "box_px": _loop_cell(area, col, row)}

    result = {}
    if score:
        result["seam_reversal"] = {"frame": edge, **region(score, x, y)}
    held = _reversal(previews[0], previews[1], previews[3], held=previews[2])
    if held[0]:
        result["seam_held_reversal"] = region(*held)
    return result


def loop_reversal(frames: list[tuple[float, Image.Image]]) -> dict | None:
    return loop_reversals(frames).get("seam_reversal")


def loop_change(frames: list[tuple[float, Image.Image]], *, chroma: bool = False, scan_box=None) -> dict | None:
    """Locate a local change at the cut above both neighboring transitions, without grading motion."""
    if len(frames) != 4 or len({im.size for _, im in frames}) != 1:
        return None
    area = scan_box or (0, 0, *frames[0][1].size)
    if min(area[2] - area[0], area[3] - area[1]) < 8:
        return None
    # A hue jump can have zero luma contrast. Compare each chroma channel
    # against its own neighbors, keeping the original L measurement separate.
    mode = "YCbCr" if chroma else "L"
    largest, region = 0.0, None
    for row in range(8):
        for col in range(8):
            box = _loop_cell(area, col, row)
            # Convert one cell at a time rather than holding four extra full-size frames.
            cells = [im.crop(box).convert(mode) for _, im in frames]
            changes = [ImageStat.Stat(ImageChops.difference(a, b)).mean for a, b in zip(cells, cells[1:])]
            for band in ((1, 2) if chroma else (0,)):
                before, cut, after = (change[band] for change in changes)
                excess = cut - max(before, after)
                if excess > largest:
                    largest = excess
                    region = {"box_px": box, "source_px": list(frames[0][1].size),
                              "before": round(before, 3), "cut": round(cut, 3), "after": round(after, 3)}
                    if chroma:
                        region["channel"] = cells[0].getbands()[band]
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
    width, height = frame.size
    buf = io.BytesIO()
    frame.save(buf, "JPEG", quality=PLANNER_JPEG_QUALITY)
    raw = buf.getvalue()
    return {"data": base64.b64encode(raw).decode("ascii"), "media_type": "image/jpeg",
            "width": width, "height": height, "jpeg_bytes": len(raw)}


def planner_jpeg(data: bytes) -> dict:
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
                        frame = Image.new("RGB", im.size, "#e5e5e5")
                        frame.paste(rgba, mask=rgba)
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


def jpeg(im: Image.Image, max_px: int = _ATTACH_MAX_PX, *, preserve_chroma: bool = False) -> dict:
    im = im.convert("RGB")
    im.thumbnail((max_px, max_px))
    buf = io.BytesIO()
    # Keep fine colored type in motion reviews. For dense sheets limit the
    # 4:4:4 upgrade only, falling back to the usual JPEG without resizing again.
    if preserve_chroma:
        im.save(buf, "JPEG", quality=_ATTACH_JPEG_QUALITY, subsampling=0)
    if not preserve_chroma or buf.tell() > _REVIEW_444_MAX_BYTES:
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
        return jpeg(contact_sheet(video_frames(path, SHEET_FRAMES)[0], _ATTACH_MAX_PX, precise=True))
    with open(path, "rb") as handle:
        data = handle.read()
    try:
        planned = planner_jpeg(data)
    except (OSError, SyntaxError, ValueError) as exc:
        raise ImageUnreadable(str(exc)) from exc
    return {"data": planned["data"], "media_type": planned["media_type"]}
