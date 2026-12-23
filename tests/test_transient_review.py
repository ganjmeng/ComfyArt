from fractions import Fraction
from struct import pack

import av
import pytest
from PIL import Image


FLASH_BOX = (40, 24, 48, 30)


def _clip(base, ticks, *, flash=None, audio_amplitude=None):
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
            frame.pts, frame.time_base = ticks[0] * 4000, Fraction(1, 8000)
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
    # A strong pulse outside the queried area should not displace its own quiet frames.
    quiet = await tool["handler"]({"url": url, "transient": True, "scan_crop": True,
                                   "crop": {"x": 0, "y": 0, "width": 16, "height": 16}})
    assert quiet["transient"]["scan_px"] == [0, 0, 16, 16]
    assert quiet["transient"]["repeated_preview"] == {"frames": 6, "first_s": 0, "last_s": 4}
    assert quiet["transient"]["score"] == 0 and quiet["transient"]["box_px"] is None
    assert tool["inputSchema"]["properties"]["transient"]["type"] == "boolean"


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
