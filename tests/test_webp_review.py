import base64
import io

import pytest
from PIL import Image


COLORS = [(240, 20, 20), (20, 220, 30), (25, 55, 240), (240, 220, 35)]


@pytest.fixture
def webp_review(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    path = fresh_user_dir / "output" / "comfyart" / "animation.webp"
    path.parent.mkdir(parents=True)
    frames = []
    for color in COLORS:
        frame = Image.new("RGBA", (64, 48))
        frame.paste((*color, 255), (32, 0, 64, 48))
        frames.append(frame)
    frames[0].save(path, save_all=True, append_images=frames[1:], lossless=True,
                   duration=[100, 300, 200, 400], loop=0)
    original = path.read_bytes()
    yield TOOLS["view_video"]["handler"], "/api/view?filename=animation.webp&subfolder=comfyart&type=output"
    assert path.read_bytes() == original


async def test_webp_review_precise_frames_and_transparent_crop(webp_review):
    view, url = webp_review
    times = [0, 0.099, 0.1, 0.4, 0.6, 0.999]
    crop = {"x": 16, "y": 8, "width": 32, "height": 24}
    result = await view({"url": url, "at_s": times, "crop": crop})
    assert result["duration_s"] == 1
    assert result["requested_at_s"] == times
    assert result["frames_at_s"] == [0, 0, 0.1, 0.4, 0.6, 0.6]
    assert result["source_px"] == [64, 48]
    assert result["crop_px"] == [16, 8, 48, 32]
    preview, = result["_images"]
    assert preview["mime"] == "image/jpeg"
    with Image.open(io.BytesIO(base64.b64decode(preview["data"]))) as sheet:
        cell_w, cell_h = sheet.width // 3, sheet.height // 2
        for i, color in enumerate(COLORS[j] for j in (0, 0, 1, 2, 3, 3)):
            x, y = i % 3 * cell_w, i // 3 * cell_h + cell_h // 3
            assert sheet.getpixel((x + cell_w // 4, y)) == pytest.approx((229, 229, 229), abs=3)
            assert sheet.getpixel((x + 3 * cell_w // 4, y)) == pytest.approx(color, abs=3)


async def test_webp_review_loop_boundary_order(webp_review):
    view, url = webp_review
    result = await view({"url": url, "loop_boundary": True})
    assert result["frames_at_s"] == [0.4, 0.6, 0, 0.1]
    assert result["loop_cut_after"] == 2


async def test_webp_review_midpoint_samples_and_out_of_range(webp_review):
    view, url = webp_review
    result = await view({"url": url, "frames": 5})
    assert result["frames_at_s"] == [0.1, 0.1, 0.4, 0.6, 0.6]
    with pytest.raises(ValueError, match="before the end"):
        await view({"url": url, "at_s": [1]})


async def test_webp_transient_uses_browser_timing_and_reports_one_cycle(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    path = fresh_user_dir / "output" / "flash.webp"
    path.parent.mkdir(parents=True, exist_ok=True)
    dark = Image.new("RGB", (32, 32), "black")
    flash = dark.copy()
    flash.paste("white", (8, 8, 12, 12))
    dark.save(path, save_all=True, append_images=[flash, dark], duration=[10, 41, 122], lossless=True)
    view = TOOLS["view_video"]["handler"]
    url = "/api/view?filename=flash.webp&type=output"
    result = await view({"url": url, "transient": True})
    assert result["cycle_frames"] == 3 and result["duration_s"] == 0.263
    assert result["frames_at_s"] == [0, 0.1, 0.141]
    assert result["transient"]["box_px"] == [8, 8, 12, 12]
    assert (await view({"url": url, "loop_boundary": True}))["frames_at_s"] == [0.141, 0, 0.1]
