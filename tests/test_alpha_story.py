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


def _chart(color, alpha):
    image = Image.new("RGBA", SIZE, (*color, 255))
    if alpha:
        image.paste((0, 240, 0, 0), (0, 0, 32, 32))
        image.paste((240, 0, 0, 128), (32, 0, 64, 32))
    return image


def _shot(path, encoder, colors, alpha):
    frames = []
    for color in colors:
        frames.append(_chart(color, alpha).tobytes())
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

    from ComfyArt.api import bot_media
    from ComfyArt.timeline import VisualClip

    clip = VisualClip({"start": 0, "duration": 0.2}, 32, 32, source)
    with pytest.raises(ValueError, match="lost its transparency"):
        clip.layer(0)
    assert clip.container is None
    with pytest.raises(ValueError, match="lost its transparency"):
        bot_media.video_frames(source, 1)


def test_default_alpha_track_and_longer_alternate(tmp_path):
    from ComfyArt.api import bot_media
    from ComfyArt.timeline import VisualClip

    encoder = ["-c:v", "libvpx-vp9", "-lossless", "1"]
    main = _shot(tmp_path / "main.webm", [*encoder, "-pix_fmt", "yuva420p"], MARKS, alpha=True)
    alt = _shot(tmp_path / "alt.webm", [*encoder, "-pix_fmt", "yuv420p"], PLAIN * 3, alpha=False)
    source = str(tmp_path / "tracks.webm")
    remux = ["ffmpeg", "-loglevel", "error", "-i", alt, "-i", main, "-map", "0:v", "-map", "1:v",
             "-c", "copy", "-disposition:v:1", "default"]
    subprocess.run([*remux, "-disposition:v:0", "0", source], check=True)
    frames, duration = bot_media.video_frames(source, 2)
    assert duration == pytest.approx(0.3) and len(frames) == 2
    joined = str(tmp_path / "result.mp4")
    ws._concat([source], joined)
    with av.open(joined) as box:
        shots = [f.to_image() for f in box.decode(video=0)]
    assert len(shots) == len(MARKS)
    for image, color in zip(shots, MARKS):
        _matte(image, color)

    ambiguous = str(tmp_path / "ambiguous.webm")
    subprocess.run([*remux, "-disposition:v:0", "default", ambiguous], check=True)
    clip = VisualClip({"start": 0, "duration": 1}, *SIZE, ambiguous)
    with pytest.raises(ValueError, match="unique default"):
        clip.layer(0)
    assert clip.container is None


@pytest.mark.parametrize("suffix,encoder", [
    ("png", None),
    ("mov", ["-c:v", "qtrle", "-pix_fmt", "argb"]),
    ("webm", ["-c:v", "libvpx-vp9", "-lossless", "1", "-pix_fmt", "yuva420p"]),
])
def test_transparent_track_reveals_picture_below(tmp_path, suffix, encoder):
    from ComfyArt.api import bot_media
    from ComfyArt.timeline import render

    blue = (0, 0, 240)
    base = str(tmp_path / "back.png")
    Image.new("RGB", SIZE, blue).save(base)
    top = tmp_path / f"top.{suffix}"
    if encoder:
        _shot(top, encoder, MARKS, alpha=True)
    else:
        _chart(MARKS[0], alpha=True).save(top)
    movie = str(tmp_path / "composite.mp4")
    render({"width": 96, "height": 32, "fps": 10, "video": [
        {"type": "image", "src": base, "start": 0, "duration": .3},
        {"type": "video" if encoder else "image", "src": str(top), "track": 1, "start": 0, "duration": .3},
    ]}, movie, resolve=str)
    with av.open(movie) as output:
        shots = [frame.to_image() for frame in output.decode(video=0)]
    assert len(shots) == 3
    for i, image in enumerate(shots):
        _rgb(image, 16, blue)
        _rgb(image, 48, (120, 0, 120))
        _rgb(image, 80, MARKS[i if encoder else 0])
    if encoder:
        # Standalone preview and the next storyboard seed use black, not hidden RGB.
        _matte(bot_media.video_frames(str(top), 1)[0][0][1], MARKS[1])
        _matte(bot_media.loop_frames(str(top))[0][0][1], MARKS[-1])


def test_circle_intersects_palette_transparency(tmp_path):
    from ComfyArt.timeline import VisualClip

    top = tmp_path / "dot.png"
    image = Image.new("P", (32, 32), 0)
    image.putpalette([0, 255, 0, 255, 0, 0])
    image.paste(1, (16, 0, 32, 32))
    image.save(top, transparency=0)
    clip = VisualClip({"type": "image", "start": 0, "duration": 1, "maskShape": "circle"}, 16, 16, str(top))
    pixels, mask, x, y = clip.layer(0)
    assert mask[8, 3, 0] == mask[0, 15, 0] == 0
    assert mask[8, 12, 0] == 1 and pixels[8, 12, 0] == 255
