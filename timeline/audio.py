from fractions import Fraction

import av
import numpy as np

from ..api.bot_media import playback_audio, playback_video, video_origin

RATE = 48000


def _runs(container, stream, end: float):
    """Resample contiguous packets together, flushing the filter at timestamp gaps."""
    first = expected = resampler = None
    parts = []
    for frame in container.decode(stream):
        when = frame.time if frame.time is not None else (expected or 0.0)
        if when >= end:
            break
        # Matroska, for example, can round consecutive timestamps to milliseconds.
        tolerance = float(frame.time_base or stream.time_base) + 1 / frame.sample_rate
        if expected is not None and when > expected + tolerance:
            parts.extend(f.to_ndarray() for f in resampler.resample(None))
            if parts:
                yield first, np.concatenate(parts, axis=1)
            parts, first = [], None
        if first is None:
            first = when
            resampler = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
        parts.extend(f.to_ndarray() for f in resampler.resample(frame))
        expected = when + frame.samples / frame.sample_rate
    if first is not None:
        parts.extend(f.to_ndarray() for f in resampler.resample(None))
        if parts:
            yield first, np.concatenate(parts, axis=1)


def _decode(path: str, offset: float, duration: float, speed: float, *, embedded=False) -> np.ndarray | None:
    """Trim and stretch each run independently, anchored to the source clock."""
    with av.open(path) as container:
        stream = playback_audio(container)
        if stream is None:
            return None
        if embedded:
            # The editor trims relative to the picture. Keep the soundtrack's
            # lead or delay instead of independently resetting the audio clock.
            video = playback_video(container)
            offset += float(video_origin(container, video) * video.time_base)
        container.seek(int(offset / stream.time_base), stream=stream, backward=True)
        parts, cursor = [], 0
        limit = round(duration * RATE)
        length = round(duration * speed * RATE)
        for first, samples in _runs(container, stream, offset + duration * speed):
            start = round((first - offset) * RATE)
            cut = samples[:, max(-start, 0):max(length - start, 0)]
            if not cut.shape[1]:
                continue
            # Running atempo across silence can move the next cue. Its output
            # length also varies, so never let it extend a run into the gap.
            at = max(round(start / speed), 0)
            count = min(limit - at, round(cut.shape[1] / speed))
            if count <= 0:
                continue
            if abs(speed - 1) > 1e-3:
                cut = _tempo(cut, speed)
            if at > cursor:
                parts.append(np.zeros((2, at - cursor), np.float32))
                cursor = at
            signal = cut[:, cursor - at:count]
            parts.append(signal)
            cursor += signal.shape[1]
    if not parts:
        return np.empty((2, 0), np.float32)
    return np.concatenate(parts, axis=1) if len(parts) > 1 else parts[0]


def _tempo(samples: np.ndarray, speed: float) -> np.ndarray:
    graph = av.filter.Graph()
    node = graph.add_abuffer(format="fltp", sample_rate=RATE, layout="stereo", time_base=Fraction(1, RATE))
    source = node
    rest = speed
    while rest > 2.0 or rest < 0.5:
        step = 2.0 if rest > 2.0 else 0.5
        stage = graph.add("atempo", str(step))
        node.link_to(stage)
        node, rest = stage, rest / step
    stage = graph.add("atempo", f"{rest:.6f}")
    node.link_to(stage)
    sink = graph.add("abuffersink")
    # atempo negotiates packed stereo. Convert it back to the two planes
    # expected by the mixer before exposing samples to NumPy.
    planar = graph.add("aformat", "sample_fmts=fltp:channel_layouts=stereo")
    stage.link_to(planar)
    planar.link_to(sink)
    graph.configure()
    frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(samples, dtype=np.float32), format="fltp", layout="stereo")
    frame.sample_rate, frame.pts, frame.time_base = RATE, 0, Fraction(1, RATE)
    source.push(frame)
    source.push(None)
    parts = []
    while True:
        try:
            parts.append(sink.pull().to_ndarray())
        except (av.error.BlockingIOError, av.error.EOFError):
            break
    return np.concatenate(parts, axis=1) if parts else samples[:, :0]


def _place(mix: np.ndarray, samples: np.ndarray, start: float, volume: float, fade_in: float, fade_out: float):
    n = samples.shape[1]
    if not n:
        return
    gain = np.full(n, volume, np.float32)
    if fade_in > 0:
        k = min(n, round(fade_in * RATE))
        gain[:k] *= np.linspace(0, 1, k, dtype=np.float32)
    if fade_out > 0:
        k = min(n, round(fade_out * RATE))
        gain[n - k:] *= np.linspace(1, 0, k, dtype=np.float32)
    at = round(start * RATE)
    end = min(mix.shape[1], at + n)
    if end > at:
        mix[:, at:end] += samples[:, : end - at] * gain[: end - at]


def mix_audio(sources: list[tuple[str, dict]], total: float, *, embedded=()) -> np.ndarray | None:
    mix = np.zeros((2, round(total * RATE)), np.float32)
    placed = False
    for attached, tracks in ((True, embedded), (False, sources)):
        for path, clip in tracks:
            speed = float(clip.get("speed", 1)) or 1.0
            duration = float(clip["duration"])
            samples = _decode(path, float(clip.get("offset", 0)), duration, speed, embedded=attached)
            if samples is None:
                continue
            _place(mix, samples, float(clip["start"]), float(clip.get("volume", 1)), float(clip.get("fadeIn", 0)), float(clip.get("fadeOut", 0)))
            placed = True
    return np.clip(mix, -1, 1) if placed else None
