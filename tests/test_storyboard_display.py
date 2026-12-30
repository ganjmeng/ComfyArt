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
