"""Exercise real clip metadata, the next-scene PNG, and the final MP4 without a provider."""
import shutil
import subprocess
from fractions import Fraction

import av
import pytest
from PIL import Image

from ComfyArt.api import wavespeed as ws

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def _chart(path, size, sar="1", *, audio=False):
    # The two halves make clipping and rotation observable.
    tone = ["-f", "lavfi", "-i", "sine=d=0.3", "-c:a", "aac"] if audio else []
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"color=white:s={size}:r=10,drawbox=x=0:y=0:w=iw/2:h=ih:c=red:t=fill,setsar={sar}",
                    *tone, "-frames:v", "3", "-threads", "1", str(path)], check=True)
    return str(path)


def test_mixed_resolution_and_aspect(tmp_path):
    inputs = [_chart(tmp_path / f"{i}.mp4", size, audio=i == 1)
              for i, size in enumerate(("96x64", "192x128", "64x96"))]
    path = str(tmp_path / "joined.mp4")
    ws._concat(inputs, path)
    with av.open(path) as movie:
        assert movie.streams.video[0].sample_aspect_ratio == 1
        assert len(movie.streams.audio) == 1
        frames = [f.to_image() for f in movie.decode(video=0)]
    assert len(frames) == 7 and all(f.size == (96, 64) for f in frames)
    assert min(frames[4].getpixel((90, 30))) > 215
    last = frames[-1]
    for x in (23, 73):
        assert max(last.getpixel((x, 30))) < 25
    for y in (4, 60):
        assert last.getpixel((30, y))[0] > 215
        assert min(last.getpixel((65, y))) > 215


def test_rotated_anamorphic_handoff(tmp_path):
    raw = _chart(tmp_path / "raw.mp4", "96x64", "2/1")
    turn = str(tmp_path / "phone.mp4")
    options = subprocess.check_output(["ffmpeg", "-hide_banner", "-h", "full"])
    if b"-display_rotation" in options:
        rotation = ["-display_rotation", "90", "-i", raw]
    else:
        rotation = ["-i", raw, "-metadata:s:v:0", "rotate=90"]
    subprocess.run(["ffmpeg", "-loglevel", "error", *rotation, "-c", "copy", turn], check=True)
    with av.open(turn) as movie:
        assert movie.streams.video[0].sample_aspect_ratio == Fraction(2, 1)
        assert next(movie.decode(video=0)).rotation == 90
    ws._last_frame(turn, str(tmp_path / "seed.png"))
    with Image.open(tmp_path / "seed.png") as png:
        seed = png.convert("RGB")
    assert seed.size == (64, 192)
    path = str(tmp_path / "joined.mp4")
    ws._concat([turn, _chart(tmp_path / "tail.mp4", "64x192")], path)
    with av.open(path) as movie:
        assert movie.streams.video[0].sample_aspect_ratio == 1
        frames = list(movie.decode(video=0))
    assert len(frames) == 5 and all(f.rotation == 0 for f in frames)
    for image in (seed, frames[2].to_image()):
        assert image.size == (64, 192)
        assert min(image.getpixel((32, 32))) > 215
        r, g, b = image.getpixel((32, 160))
        assert r > 215 and max(g, b) < 35


def _swatch(path, matrix):
    # Equivalent limited-range red-orange patches under BT.601 and BT.709.
    # Write the VUI after encoding so ffmpeg cannot rematrix the raw fixture.
    y, u, v = (87, 104, 197) if matrix == 1 else (98, 96, 198)
    data = b"".join(bytes([level]) * 4096 + bytes([u]) * 1024 + bytes([v]) * 1024
                    for level in (y - 12, y - 6, y))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p",
                    "-s", "64x64", "-r", "10", "-i", "-", "-c:v", "libx264", "-qp", "0",
                    "-bsf:v", f"h264_metadata=matrix_coefficients={matrix}",
                    "-threads", "1", str(path)], input=data, check=True)
    with av.open(str(path)) as box:
        last = list(box.decode(video=0))[-1]
        assert last.colorspace == matrix
        assert [memoryview(p)[0] for p in last.planes] == [y, u, v]
    return str(path)


@pytest.mark.parametrize("order", [(2, 1), (1, 2)])
def test_tagged_and_untagged_brand_frames(tmp_path, order):
    paths = [_swatch(tmp_path / f"{m}.mp4", m) for m in order]
    target = (206, 51, 31)
    for path in paths:
        ws._last_frame(path, str(tmp_path / "seed.png"))
        with Image.open(tmp_path / "seed.png") as seed:
            assert seed.getpixel((32, 32)) == pytest.approx(target, abs=3)
    out = str(tmp_path / "joined.mp4")
    ws._concat(paths, out)
    with av.open(out) as box:
        frames = list(box.decode(video=0))
        assert len(frames) == 5
        for frame in (frames[2], frames[-1]):
            assert frame.to_image().getpixel((32, 32)) == pytest.approx(target, abs=5)
        assert all(f.colorspace == (6 if order[0] == 2 else 1) for f in frames)


@pytest.mark.parametrize("main_frames", [4, 8])
def test_default_video_across_preview_handoff_export_and_finish(tmp_path, main_frames):
    from ComfyArt.api import bot_media
    from ComfyArt.bot import agent_loop, self_check
    from ComfyArt.timeline import VisualClip

    # The red alternate is first. Include leading audio so FFmpeg's absolute
    # stream index and the video ordinal cannot accidentally coincide.
    path = str(tmp_path / "tracks.mp4")
    subprocess.run([
        "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=d=2",
        "-f", "lavfi", "-i", f"color=red:s=96x64:r=4:d={(12 - main_frames) / 4}",
        "-f", "lavfi", "-i", f"color=blue:s=64x96:r=4:d={main_frames / 4}",
        "-map", "0:a", "-map", "1:v", "-map", "2:v", "-threads", "1",
        "-disposition:v:0", "0", "-disposition:v:1", "default", path,
    ], check=True)
    with av.open(path) as box:
        assert [(s.index, s.frames, s.disposition.value & 1) for s in box.streams.video] == [
            (1, 12 - main_frames, 0), (2, main_frames, 1),
        ]
    for frames, duration in (bot_media.video_frames(path, 2), bot_media.loop_frames(path)):
        assert duration == main_frames / 4
        assert frames and all(im.size == (64, 96) and im.getpixel((32, 48))[2] > 220 for _, im in frames)
    clip = VisualClip({"start": 0, "duration": 1}, 64, 96, path)
    try:
        assert clip.layer(0)[0][48, 32, 2] > 220
    finally:
        clip.close()
    ws._last_frame(path, str(tmp_path / "next.png"))
    with Image.open(tmp_path / "next.png") as seed:
        assert seed.size == (64, 96) and seed.getpixel((32, 48))[2] > 220
    joined = str(tmp_path / "joined.mp4")
    ws._concat([path, path], joined, muted=True)
    with av.open(joined) as movie:
        shots = [f.to_image() for f in movie.decode(video=0)]
        assert len(shots) == 2 * main_frames - 1
        assert all(im.size == (64, 96) and im.getpixel((32, 48))[2] > 220 for im in shots)
    with open(path, "rb") as file:
        args = file.fileno(), path, "video", (tmp_path / "tracks.mp4").stat().st_size
        if main_frames == 4:
            with pytest.raises(self_check.ShortClip):
                agent_loop._paired_decodable(*args, requested_seconds=2)
        else:
            assert agent_loop._paired_decodable(*args, requested_seconds=2)


def test_playback_video_excludes_artwork_and_refuses_ambiguous_defaults():
    from types import SimpleNamespace
    from av.stream import Disposition as Flag
    from ComfyArt.api.bot_media import playback_video

    def select(*flags):
        videos = [SimpleNamespace(index=i, disposition=flag) for i, flag in enumerate(flags)]
        return playback_video(SimpleNamespace(streams=SimpleNamespace(video=videos))).index

    poster = Flag.attached_pic | Flag.default
    assert select(poster, Flag.timed_thumbnails, Flag(0)) == 2
    with pytest.raises(ValueError, match="no playable"):
        select(poster)
    for flag in Flag(0), Flag.default:
        with pytest.raises(ValueError, match="unique default"):
            select(flag, flag)


@pytest.mark.parametrize("delay", [0, 2])
def test_preview_uses_picture_span_with_longer_audio(tmp_path, delay):
    from ComfyArt.api import bot_media

    path = str(tmp_path / "tail.mkv")
    subprocess.run([
        "ffmpeg", "-loglevel", "error", "-itsoffset", str(delay), "-f", "lavfi", "-i",
        "color=red:s=96x64:r=8:d=1,drawbox=c=blue:t=fill:enable='gte(t,0.5)'",
        "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono:d=5",
        "-threads", "1", "-c:v", "ffv1", "-c:a", "pcm_s16le", path,
    ], check=True)
    middle, duration = bot_media.video_frames(path, 1)
    assert duration == pytest.approx(1)
    assert middle[0][0] == pytest.approx(0.5) and middle[0][1].getpixel((32, 32))[2] > 220
    sheet, _ = bot_media.video_frames(path, 4)
    assert [t for t, _ in sheet] == pytest.approx([0.125, 0.375, 0.625, 0.875])
    assert [im.getpixel((32, 32))[0] > 220 for _, im in sheet] == [True, True, False, False]
    cut, seconds = bot_media.loop_frames(path)
    assert seconds == pytest.approx(1)
    assert [t for t, _ in cut] == pytest.approx([0.75, 0.875, 0, 0.125])
