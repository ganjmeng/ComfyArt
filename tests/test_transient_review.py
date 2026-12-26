from fractions import Fraction
from struct import pack
from types import SimpleNamespace

import av
import pytest
from PIL import Image


FLASH_BOX = (40, 24, 48, 30)


def _clip(base, ticks, *, flash=None, audio_amplitude=None, audio_start_tick=None):
    folder = base / "output" / "comfyart"
    folder.mkdir(parents=True, exist_ok=True)
    with av.open(str(folder / "transient.mkv"), "w") as out:
        stream = out.add_stream("ffv1", rate=2)
        codec = stream.codec_context
        codec.width, codec.height, codec.pix_fmt = 64, 48, "yuv420p"
        if audio_amplitude is not None:
            audio = out.add_stream("pcm_s16le", rate=8000)
            audio.codec_context.layout = "mono"
        for tick in ticks:
            image = Image.new("RGB", (64, 48), "black")
            if tick == flash:
                image.paste("white", FLASH_BOX)
            frame = av.VideoFrame.from_image(image)
            frame.pts, frame.time_base = tick, Fraction(1, 2)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
        if audio_amplitude is not None:
            frame = av.AudioFrame(format="s16", layout="mono", samples=8000)
            frame.sample_rate = 8000
            start_tick = ticks[0] if audio_start_tick is None else audio_start_tick
            frame.pts, frame.time_base = start_tick * 4000, Fraction(1, 8000)
            frame.planes[0].update(pack("<hh", audio_amplitude, -audio_amplitude) * 4000)
            for packet in audio.encode(frame) + audio.encode():
                out.mux(packet)
    return "/api/view?filename=transient.mkv&subfolder=comfyart&type=output"


@pytest.mark.parametrize(
    ("route", "audio_amplitude", "expected"),
    [
        pytest.param({}, None, 0, id="default-no-audio"),
        pytest.param({"at_s": [0.5]}, 0, 1, id="at_s-silent-pcm"),
        pytest.param({"loop_boundary": True}, 2000, 1, id="loop_boundary-non-silent-pcm"),
        pytest.param({"transient": True}, 2000, 1, id="transient-non-silent-pcm"),
    ],
)
async def test_view_video_reports_audio_streams(fresh_user_dir, audio_amplitude, expected, route):
    from ComfyArt.api.mcp_tools.media import TOOLS

    url = _clip(fresh_user_dir, [0, 1, 2, 3], audio_amplitude=audio_amplitude)
    result = await TOOLS["view_video"]["handler"]({"url": url, **route})
    assert result["source_px"] == [64, 48]
    assert result["frames_at_s"]
    assert result["_images"][0]["data"]
    assert type(result["audio_streams"]) is int
    assert result["audio_streams"] == expected


async def test_video_review_sees_alpha_only_flash(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    path = fresh_user_dir / "output" / "mark.mkv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(path), "w") as out:
        stream = out.add_stream("ffv1", rate=4)
        codec = stream.codec_context
        codec.width, codec.height, codec.pix_fmt = 65, 48, "bgra"
        for tick, alpha in enumerate((0, 0, 128, 0, 0, 255, 255, 0)):
            # The left side keeps fading in while the mark on the right
            # flashes once, then changes for two frames and returns.
            row = bytes((24, 48, 96, tick * 20)) * 32 + bytes((24, 48, 96, alpha)) * 33
            frame = av.VideoFrame(65, 48, "bgra")
            frame.pts, frame.time_base = tick, Fraction(1, 4)
            plane = frame.planes[0]
            plane.update(row.ljust(plane.line_size, b"\0") * 48)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)

    view = TOOLS["view_video"]["handler"]
    args = {"url": "/api/view?filename=mark.mkv&type=output", "transient": True}
    visible = await view({**args, "matte": "#FFFFFF"})
    assert visible["preview_matte"] == "#ffffff"
    assert visible["frames_at_s"] == [0.25, 0.5, 0.75]
    assert visible["transient"]["score"] == 116
    # The stronger change lasts two frames. The single-frame sheet stays on
    # the first flash, with separate seek times to inspect the held one.
    hold = visible["transient"]["held_reversal"]
    assert (hold["frames"], hold["duration_ms"], hold["score"]) == (2, 500, 231)
    assert hold["box_px"][0] >= 32 and "repeated_preview" not in visible["transient"]
    check = await view({"url": args["url"], "matte": "#ffffff", "at_s": hold["at_s"]})
    assert check["frames_at_s"] == [1, 1.5, 1.75]
    hidden = await view({**args, "matte": "#603018"})
    assert hidden["transient"]["score"] == 0
    assert "held_reversal" not in hidden["transient"]


async def test_view_video_uses_video_duration_with_an_audio_tail(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    view = TOOLS["view_video"]["handler"]
    url = _clip(fresh_user_dir, [0, 1, 2, 3], audio_amplitude=2000, audio_start_tick=4)
    sampled = await view({"url": url, "frames": 4})
    assert sampled["frames_at_s"] == [0, 0.5, 1, 1.5]
    with pytest.raises(ValueError, match="at_s must be before the end of the video"):
        await view({"url": url, "at_s": [2.25]})

    boundary = await view({"url": url, "loop_boundary": True})
    transient = await view({"url": url, "transient": True})
    for result in (sampled, boundary, transient):
        assert result["duration_s"] == 2
        assert result["container_duration_s"] == 3
        assert result["audio_streams"] == 1
        assert result.get("duration_estimated") is not True


def test_video_duration_estimated_when_last_frame_has_no_duration():
    from ComfyArt.api.bot_media import video_duration

    video = SimpleNamespace(duration=None, time_base=Fraction(1, 2))
    streams = SimpleNamespace(video=[video], audio=[object()])
    container = SimpleNamespace(streams=streams, duration=3 * av.time_base)
    last = SimpleNamespace(pts=3, duration=None)
    metadata = {}

    assert video_duration(container, 0, last=last, metadata=metadata) == 3
    assert metadata["duration_estimated"] is True


async def test_transient_review_finds_a_local_flash_in_the_penultimate_frame(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    tool = TOOLS["view_video"]
    url = _clip(fresh_user_dir, [8, 9, 10, 12, 15, 16], flash=15)
    crop = {"x": 32, "y": 18, "width": 24, "height": 18}
    result = await tool["handler"]({"url": url, "transient": True, "crop": crop})
    assert result["frames_at_s"] == [2, 3.5, 4]
    assert result["crop_px"] == [32, 18, 56, 36]
    assert result["transient"]["box_px"] == list(FLASH_BOX)
    assert result["transient"]["frames_scanned"] == 6
    assert result["transient"]["score"] > 0
    # These are starts relative to the first displayed frame, even with irregular PTS.
    assert result["transient"]["repeated_preview"] == {"frames": 4, "first_s": 0, "last_s": 2}
    step = result["transient"]["peak_step"]
    assert step["rgb_mae"] == step["p95"] > 0
    series = result["transient"]["strongest_steps"]
    assert series["rgb_mae"] == [step["rgb_mae"]] * 2
    assert (await tool["handler"]({"url": url, "at_s": series["at_s"]}))["frames_at_s"] == [3.5, 4]
    assert (await tool["handler"]({"url": url, "at_s": step["at_s"]}))["frames_at_s"] == [2, 3.5]
    # A strong pulse outside the queried area should not displace its own quiet frames.
    quiet = await tool["handler"]({"url": url, "transient": True, "scan_crop": True,
                                   "crop": {"x": 0, "y": 0, "width": 16, "height": 16}})
    assert "peak_step" not in quiet["transient"]
    assert "strongest_steps" not in quiet["transient"]
    assert quiet["transient"]["scan_px"] == [0, 0, 16, 16]
    assert quiet["transient"]["repeated_preview"] == {"frames": 6, "first_s": 0, "last_s": 4}
    assert quiet["transient"]["score"] == 0 and quiet["transient"]["box_px"] is None
    assert tool["inputSchema"]["properties"]["transient"]["type"] == "boolean"


async def test_longest_visible_repeat_can_have_fewer_frames(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    # Four matching frames for 2 s, a flash, then two matching frames at least 4 s apart.
    url = _clip(fresh_user_dir, [10, 11, 12, 13, 14, 15, 23], flash=14)
    view = TOOLS["view_video"]["handler"]
    review = (await view({"url": url, "transient": True}))["transient"]
    assert review["repeated_preview"]["frames"] == 4
    pause = review["repeated_preview_by_time"]
    assert pause == {"frames": 2, "first_s": 2.5, "last_s": 6.5, "duration_ms": 4000,
                     "at_s": 4.5, "lower_bound": True}
    assert (await view({"url": url, "at_s": [pause["at_s"]]}))["frames_at_s"] == [2.5]


def test_opening_and_loop_hold_follow_the_selected_region(tmp_path):
    from ComfyArt.api.bot_media import animated_image

    # Each full frame changes, but the caption spans the loop boundary.
    box = (4, 8, 36, 20)
    frames = []
    for i, color in enumerate(("red", "red", "blue", "red", "red")):
        frame = Image.new("RGB", (40, 24), (20 * i, 30, 80))
        frame.paste(color, box)
        frames.append(frame)
    path = str(tmp_path / "caption.png")
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=[40, 75, 120, 30, 55], loop=2)
    whole = animated_image(path, transient=True)[2]
    assert whole["initial_preview"]["duration_ms"] == 40
    assert "seam_preview_ms" not in whole
    local = animated_image(path, transient=True, scan_box=box)[2]
    assert local["initial_preview"]["duration_ms"] == 115
    assert local["final_preview"]["duration_ms"] == 85
    assert local["seam_preview_ms"] == 200
    step = local["peak_step"]
    assert step["rgb_mae"] == 170  # Red to blue, averaged across all three channels.
    assert [t for t, _ in animated_image(path, at_s=step["at_s"])[0]] == [0.04, 0.115]
    times = [local[key]["at_s"] for key in ("initial_preview", "final_preview")]
    assert [t for t, _ in animated_image(path, at_s=times)[0]] == [0.04, 0.265]


def test_final_preview_counts_the_last_frame_only_with_matching_track_duration(tmp_path):
    from ComfyArt.api.bot_media import transient_frames, video_frames

    # Nonzero origin. The same end card lasts 80 + 290 ms at variable rate.
    path = str(tmp_path / "title.mov")
    with av.open(path, "w") as out:
        stream = out.add_stream("png", rate=25)
        codec = stream.codec_context
        codec.width, codec.height, codec.pix_fmt = 64, 48, "rgb24"
        codec.time_base = stream.time_base = Fraction(1, 1000)
        for start, delay, color in [(1000, 100, "red"), (1100, 330, "blue"),
                                    (1430, 80, "white"), (1510, 290, "white")]:
            frame = av.VideoFrame.from_image(Image.new("RGB", (64, 48), color))
            frame.pts, frame.time_base = start, Fraction(1, 1000)
            for packet in stream.encode(frame):
                packet.duration = delay
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)

    _, _, report = transient_frames(path)
    hold = report["repeated_preview_by_time"]
    assert hold["duration_ms"] == 370 and hold["lower_bound"] is False
    assert report["final_preview"] == hold
    frames, _ = video_frames(path, 1, at_s=[hold["at_s"]])
    assert frames[0][0] == 0.51 and frames[0][1].getpixel((0, 0)) == (255, 255, 255)


async def test_transient_review_returns_three_frames_on_a_static_clip(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    url = _clip(fresh_user_dir, [8, 9, 12])
    result = await TOOLS["view_video"]["handler"]({"url": url, "transient": True})
    assert result["frames_at_s"] == [0, 0.5, 2]
    assert result["transient"]["frames_scanned"] == 3
    assert result["transient"]["score"] == 0
    assert result["transient"]["box_px"] is None


async def test_transient_review_rejects_conflicts_and_requires_three_frames(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    view = TOOLS["view_video"]["handler"]
    args = {"url": _clip(fresh_user_dir, [8, 9, 10]), "transient": True}
    for conflict in ({"at_s": [0]}, {"loop_boundary": True}, {"frames": 3}, {"start": 0}, {"end": 1}):
        with pytest.raises(ValueError, match="transient"):
            await view({**args, **conflict})
    args["url"] = _clip(fresh_user_dir, [8, 9])
    with pytest.raises(ValueError, match="transient"):
        await view(args)


async def test_boundary_locates_a_long_interior_hold_without_guessing_the_video_end(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    view = TOOLS["view_video"]["handler"]
    url = _clip(fresh_user_dir, [8, 9, 10, 15, 16, 17])
    result = await view({"url": url, "loop_boundary": True})
    assert result["frames_at_s"] == [4, 4.5, 0, 0.5]
    hold = result["longest_hold"]
    assert hold == {"at_s": 2.25, "duration_ms": 2500, "median_ms": 500,
                    "intervals": 5, "includes_last": False}
    detail = await view({"url": url, "at_s": [hold["at_s"]]})
    assert detail["frames_at_s"] == [1] and "longest_hold" not in detail


async def test_loop_boundary_finds_a_flash_at_either_end(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    view = TOOLS["view_video"]["handler"]
    ticks = [8, 9, 10, 11]
    for frame, flash in (("first", ticks[0]), ("last", ticks[-1])):
        url = _clip(fresh_user_dir, ticks, flash=flash)
        result = await view({"url": url, "loop_boundary": True})
        assert "loop_change" not in result
        reversal = result["seam_reversal"]
        assert reversal["frame"] == frame
        assert reversal["box_px"] == list(FLASH_BOX)
        assert reversal["score"] > 200

    for clip_ticks, flash in ((ticks, None), (ticks[:3], ticks[0])):
        url = _clip(fresh_user_dir, clip_ticks, flash=flash)
        result = await view({"url": url, "loop_boundary": True})
        assert "seam_reversal" not in result


def test_loop_boundary_locates_a_two_frame_reversal_with_independent_motion():
    from ComfyArt.api.bot_media import loop_reversals

    frames = [(i, Image.new("RGB", (128, 128))) for i in (2, 3, 0, 1)]
    for i in (1, 2):
        frames[i][1].paste("red", (48, 16, 56, 32))
    # Adjacent motion inside the same cell should not contribute to the held score.
    frames[1][1].paste("white", (56, 16, 64, 32))
    frames[2][1].paste("cyan", (56, 16, 64, 32))
    frames[2][1].paste("white", (0, 0, 16, 16))
    report = loop_reversals(frames)
    assert report["seam_held_reversal"] == {"box_px": [48, 16, 64, 32], "score": 128}
    assert report["seam_reversal"]["frame"] == "first"
    frames[3][1].paste("#010101", (48, 16, 56, 32))
    assert "seam_held_reversal" not in loop_reversals(frames)
    frames[3][1].paste("black", (48, 16, 56, 32))
    frames[2][1].paste("blue", (48, 16, 56, 32))
    assert "seam_held_reversal" not in loop_reversals(frames)


async def test_motion_preview_preserves_thin_color_strokes(fresh_user_dir):
    import base64
    import io

    from ComfyArt.api.mcp_tools.media import TOOLS

    path = fresh_user_dir / "output" / "strokes.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    # Equal-luma strokes disappear with 2x2 chroma subsampling. Keep the
    # single sampled frame at native scale, with its caption below the art.
    art = Image.new("RGB", (1536, 64), "#009fa0")
    for x in range(32, 96, 2):
        art.paste("#e04040", (x, 8, x + 1, 56))
    second = art.copy()
    second.paste("white", (0, 0, 16, 16))
    art.save(path, save_all=True, default_image=True, append_images=[art, second], duration=100)
    view = TOOLS["view_video"]["handler"]
    for route in ({"poster_only": True}, {"at_s": [0.05]}):
        result = await view({"url": "/api/view?filename=strokes.png&type=output", **route})
        with Image.open(io.BytesIO(base64.b64decode(result["_images"][0]["data"]))) as preview:
            assert preview.getpixel((64, 32))[0] - preview.getpixel((65, 32))[0] > 150


def test_motion_preview_falls_back_to_attachment_encoding(monkeypatch):
    from ComfyArt.api import bot_media

    art = Image.new("RGB", (64, 64), "red")
    default = bot_media.jpeg(art)
    assert bot_media.jpeg(art, preserve_chroma=True) != default
    monkeypatch.setattr(bot_media, "_REVIEW_444_MAX_BYTES", 1)
    assert bot_media.jpeg(art, preserve_chroma=True) == default


@pytest.mark.parametrize("source,tile,cols", [((540, 960), (384, 683), 4), ((960, 540), (647, 364), 2)])
def test_full_sheet_uses_display_aspect_without_reordering_frames(source, tile, cols):
    from ComfyArt.api.bot_media import contact_sheet

    frames = [(i / 4, Image.new("RGB", source, (32 * i, 128, 64))) for i in range(8)]
    sheet = contact_sheet(frames, 1536, precise=True)
    w, h = tile
    rows = len(frames) // cols
    assert sheet.width == cols * w and sheet.height <= 1536
    stride = sheet.height // rows
    for i, (_, frame) in enumerate(frames):
        x, y = (i % cols) * w, (i // cols) * stride
        assert sheet.getpixel((x + w - 1, y + h - 1)) == frame.getpixel((0, 0))
        assert sheet.crop((x, y + h, x + w, y + stride)).getbbox()


@pytest.mark.parametrize("width,height,cols", [(1536, 96, 1), (96, 1516, 9)])
def test_detail_sheet_fits_wide_and_tall_copy_in_order(width, height, cols):
    from ComfyArt.api.bot_media import contact_sheet

    frames = []
    for i in range(9):
        image = Image.new("RGB", (width + 2, height + 2), "magenta")
        image.paste((20 * i, 180, 64), (1, 1, width + 1, height + 1))
        frames.append((3599.875 + i / 8, image))
    sheet = contact_sheet(frames, 1536, precise=True, crop_box=[1, 1, width + 1, height + 1])
    assert sheet.size == (cols * width, (9 // cols) * (height + 20))
    for i in range(9):
        x, y = (i % cols) * width, (i // cols) * (height + 20)
        assert sheet.getpixel((x, y)) == sheet.getpixel((x + width - 1, y + height - 1)) == (20 * i, 180, 64)
        assert sheet.crop((x, y + height, x + width, y + height + 20)).getbbox()


async def test_loop_scan_ignores_stronger_motion_outside_the_caption(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    view = TOOLS["view_video"]["handler"]
    path = fresh_user_dir / "output" / "caption.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = [Image.new("RGB", (96, 64)) for _ in range(4)]
    for i, frame in enumerate(frames):
        frame.paste((i, 0, 0), (0, 0, 1, 1))
        if i in (3, 0):
            frame.paste("white", (12, 8, 36, 24))
            frame.paste((0, 0, 128), (51, 16, 55, 19))
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100, loop=0)
    args = {"url": "/api/view?filename=caption.png&type=output", "loop_boundary": True,
            "crop": {"x": 43, "y": 13, "width": 32, "height": 24}}
    whole = await view(args)
    assert whole["seam_held_reversal"]["score"] == 255
    assert "loop_scan_px" not in whole
    focused = await view({**args, "scan_crop": True})
    assert focused["loop_scan_px"] == [43, 13, 75, 37]
    assert focused["seam_held_reversal"] == {"box_px": [51, 16, 55, 19], "score": 128}
    assert focused["_images"] == whole["_images"]
    assert focused["frames_at_s"] == whole["frames_at_s"]


@pytest.mark.parametrize("codec", ["libvpx", "libvpx-vp9"])
def test_webm_alpha_survives_seek_and_short_review(tmp_path, codec):
    from ComfyArt.api.bot_media import loop_review, transient_frames, video_frames

    if codec not in av.codecs_available:
        pytest.skip(f"requires {codec}")
    path = str(tmp_path / "mark.webm")
    with av.open(path, "w") as out:
        stream = out.add_stream(codec, rate=2)
        ctx = stream.codec_context
        ctx.width, ctx.height, ctx.pix_fmt = 64, 48, "yuva420p"
        ctx.options = {"auto-alt-ref": "0"}
        for tick, alpha in enumerate((0, 0, 255, 0, 0, 128)):
            frame = av.VideoFrame(64, 48, "yuva420p")
            frame.pts, frame.time_base = tick, Fraction(1, 2)
            for plane, value in zip(frame.planes, (16, 128, 128, alpha)):
                plane.update(bytes([value]) * plane.buffer_size)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)

    samples, _ = video_frames(path, 2, at_s=[0, 2.5], matte="#ffffff")
    assert [t for t, _ in samples] == [0, 2.5]
    assert min(samples[0][1].getpixel((32, 24))) >= 250
    assert 120 <= samples[1][1].getpixel((32, 24))[0] <= 134
    seam, _, _ = loop_review(path)
    assert [t for t, _ in seam] == [2, 2.5, 0, 0.5]
    assert seam[2][1].getpixel((32, 24))[0] >= 224
    pulse, _, report = transient_frames(path)
    assert report["frames_scanned"] == 6 and report["score"] >= 220
    assert pulse[1][0] == 1
