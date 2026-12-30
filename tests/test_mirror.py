"""Real display metadata. No upload, model, or remote calls."""
import base64
import io
import shutil
import subprocess

import av
import pytest
from PIL import Image

from ComfyArt.api import bot_media, wavespeed as ws
from ComfyArt.api.mcp_tools import media


def _quadrants(im, tile=1):
    w, h = im.width / tile, im.height / tile
    def classify(x, y):
        r, g, b = im.getpixel((int(w*x), int(h*y)))[:3]
        if min(r, g, b) > 200:
            return 'W'
        return 'RGB'[max(range(3), key=(r, g, b).__getitem__)]
    return ''.join(classify(x, y) for y in (.25, .75) for x in (.25, .75))


@pytest.fixture(scope="module")
def chart(tmp_path_factory):
    if not shutil.which("ffmpeg") or b"-display_hflip" not in subprocess.check_output(
            ["ffmpeg", "-hide_banner", "-h", "full"], stderr=subprocess.STDOUT):
        pytest.skip("requires FFmpeg display matrix flags")
    p = tmp_path_factory.mktemp("matrix") / "raw.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=red:s=144x96:r=10,drawbox=x=72:y=0:w=72:h=48:c=lime:t=fill,"
                    "drawbox=x=0:y=48:w=72:h=48:c=blue:t=fill,drawbox=x=72:y=48:w=72:h=48:c=white:t=fill",
                    "-frames:v", "6", "-threads", "1", str(p)], check=True)
    return p


@pytest.mark.parametrize("angle,mirror,want", [
    (0, True, "GRWB"), (90, True, "WGBR"),
    (180, True, "BWRG"), (270, True, "RBGW"), (0, False, "RGBW"),
    (90, False, "GWRB"), (180, False, "WBGR"), (270, False, "BRWG"),
])
async def test_mirror_direction(chart, tmp_path, monkeypatch, angle, mirror, want):
    path, png, movie = map(str, (tmp_path/"input.mp4", tmp_path/"seed.png", tmp_path/"out.mp4"))
    flags = ["-display_rotation", str(angle)] + (["-display_hflip"] if mirror else [])
    subprocess.run(["ffmpeg", "-loglevel", "error", *flags, "-i", str(chart), "-c", "copy", path], check=True)
    with av.open(path) as clip:
        first = next(clip.decode(video=0))
        assert _quadrants(first.to_image()) == "RGBW"
        if mirror:
            assert first.side_data.get('DISPLAYMATRIX') is not None
    size = (96, 144) if angle % 180 else (144, 96)
    ws._last_frame(path, png)
    ws._concat([path, path], movie)
    with av.open(movie) as clip:
        frames = list(clip.decode(video=0))
        assert len(frames) == 11
        assert all(f.side_data.get("DISPLAYMATRIX") is None for f in frames)
        joined = [f.to_image() for f in frames]
    monkeypatch.setattr(media, "view_path", lambda _: path)
    monkeypatch.setattr(bot_media, "view_path", lambda _: path)
    preview = bot_media.render_attachment("demo.mp4")
    def jpeg(data):
        return Image.open(io.BytesIO(base64.b64decode(data)))
    panes = [jpeg(preview["data"])]
    for opts in ({"frames": 4}, {"loop_boundary": True}):
        result = await media.TOOLS["view_video"]["handler"]({"url": "demo.mp4", **opts})
        panes.append(jpeg(result["_images"][0]["data"]))
    with Image.open(png) as seed:
        got = [_quadrants(seed), *[_quadrants(p, 2) for p in panes], _quadrants(joined[0]), _quadrants(joined[6])]
        print('handoff,attachment,review,loop,scene1,scene2', angle, mirror, want, got, seed.size, joined[0].size)
        assert got == [want] * len(got)
        assert seed.size == size and all(im.size == size and _quadrants(im) == want for im in joined)
        # Measure the artwork, excluding the separate time strip on each row.
        caption = 32 if size[0] > size[1] else 20
        assert all(abs(p.width / (p.height - 2 * caption) - size[0] / size[1]) < .005 for p in panes)


def test_rotation_only_and_unsupported_matrix():
    from types import SimpleNamespace
    import struct

    frame = SimpleNamespace(width=144, height=96, rotation=-90)
    stream = SimpleNamespace(sample_aspect_ratio=1)
    assert ws._display_geometry(stream, frame) == ((96, 144), Image.Transpose.ROTATE_270)

    class Matrix(bytes):
        buffer_size = 36

    # A sheared frame must not be silently converted into a quarter turn.
    frame.side_data = {"DISPLAYMATRIX": Matrix(struct.pack("=9i", 65536, 512, 0, 0, 65536, 0, 0, 0, 1 << 30))}
    assert bot_media._display_op(frame) is None
    with pytest.raises(ws.WaveSpeedError, match="orthogonal"):
        ws._display_geometry(stream, frame)
