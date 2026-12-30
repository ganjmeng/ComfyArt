"""Transparent storyboard footage must be flattened before RGB is discarded."""
import shutil
import subprocess

import pytest
from PIL import Image

av = pytest.importorskip("av")
from ComfyArt.api import wavespeed as ws

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")

SIZE = (96, 32)
MARKS = [(240, 240, 0), (0, 220, 240), (240, 0, 240)]
PLAIN = [(220, 30, 30), (30, 220, 30), (30, 30, 220)]


def _shot(path, encoder, colors, alpha):
    frames = []
    for color in colors:
        image = Image.new("RGBA", SIZE, (*color, 255))
        if alpha:
            image.paste((0, 240, 0, 0), (0, 0, 32, 32))
            image.paste((240, 0, 0, 128), (32, 0, 64, 32))
        frames.append(image.tobytes())
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "rawvideo",
                    "-pix_fmt", "rgba", "-s", "96x32", "-r", "10", "-i", "-",
                    "-threads", "1", *encoder, str(path)],
                   input=b"".join(frames), check=True)
    return str(path)


def _rgb(image, x, expected):
    assert image.getpixel((x, 16)) == pytest.approx(expected, abs=12)


def _matte(image, color):
    assert image.mode == "RGB"
    _rgb(image, 16, (0, 0, 0))
    _rgb(image, 48, (120, 0, 0))
    _rgb(image, 80, color)


@pytest.mark.parametrize(("suffix", "encoder", "decoder"), [
    ("webm", ["-c:v", "libvpx-vp9", "-lossless", "1", "-pix_fmt", "yuva420p"],
     ["-c:v", "libvpx-vp9"]),
    ("mov", ["-c:v", "qtrle", "-pix_fmt", "argb"], []),
])
def test_alpha_storyboard(tmp_path, suffix, encoder, decoder):
    source = _shot(tmp_path / f"alpha.{suffix}", encoder, MARKS, alpha=True)
    rgba = subprocess.check_output(["ffmpeg", "-loglevel", "error", *decoder,
                                   "-i", source, "-frames:v", "1", "-f", "rawvideo",
                                   "-pix_fmt", "rgba", "-threads", "1", "-"])
    assert Image.frombytes("RGBA", SIZE, rgba).getpixel((16, 16)) == pytest.approx(
        (0, 240, 0, 0), abs=5)

    png = str(tmp_path / "last.png")
    ws._last_frame(source, png)
    with Image.open(png) as image:
        _matte(image, MARKS[-1])

    plain = _shot(tmp_path / "plain.mp4", ["-pix_fmt", "yuv420p"], PLAIN, alpha=False)
    out = str(tmp_path / "story.mp4")
    ws._concat([source, plain, source], out)
    with av.open(out) as box:
        stream = box.streams.video[0]
        frames = list(box.decode(video=0))
        assert [10 * frame.pts * frame.time_base for frame in frames] == list(range(7))
        assert 10 * stream.duration * stream.time_base == 7
        for frame, color in zip(frames[:3] + frames[5:], MARKS + MARKS[1:]):
            _matte(frame.to_image(), color)
        for frame, color in zip(frames[3:5], PLAIN[1:]):
            _rgb(frame.to_image(), 16, color)


def test_webm_missing_declared_alpha(tmp_path):
    source = str(tmp_path / "invalid.webm")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=green:s=32x32:r=10:d=0.2", "-c:v", "libvpx-vp9",
                    "-pix_fmt", "yuv420p", "-threads", "1", "-metadata:s:v:0",
                    "alpha_mode=1", source], check=True)

    png = tmp_path / "tail.png"
    with pytest.raises(ws.WaveSpeedError, match="lost its transparency"):
        ws._last_frame(source, str(png))
    assert not png.exists()

    movie = tmp_path / "joined.mp4"
    with pytest.raises(ws.WaveSpeedError, match="lost its transparency"):
        ws._concat([source], str(movie))
    assert not movie.exists()
