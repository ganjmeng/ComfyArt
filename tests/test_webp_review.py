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


async def test_repeated_endpoints_combine_holds_before_crop(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    path = fresh_user_dir / "output" / "comfyart" / "seam.webp"
    path.parent.mkdir(parents=True, exist_ok=True)
    view = TOOLS["view_video"]["handler"]
    args = {"url": "/api/view?filename=seam.webp&subfolder=comfyart&type=output",
            "loop_boundary": True, "crop": {"x": 0, "y": 0, "width": 32, "height": 32}}
    start = Image.new("RGB", (64, 32), COLORS[0])
    middle = Image.new("RGB", start.size, COLORS[1])
    end = start.copy()
    for plays, changed in [(0, False), (1, False), (2, True)]:
        if changed:
            end.putpixel((63, 31), COLORS[2])
        start.save(path, save_all=True, append_images=[middle, end], lossless=True,
                   duration=[75, 80, 95], loop=plays)
        result = await view(args)
        assert result["seam_timing_ms"] == {"first": 75, "last": 95, "median": 80}
        assert result.get("seam_hold_min_ms") == (170 if plays == 0 else None)


async def test_webp_review_loop_boundary_order(webp_review):
    view, url = webp_review
    result = await view({"url": url, "loop_boundary": True})
    assert result["frames_at_s"] == [0.4, 0.6, 0, 0.1]
    assert result["loop_cut_after"] == 2
    assert result["play_count"] == 0
    assert result["seam_timing_ms"] == {"first": 100, "last": 400, "median": 250}
    assert result["longest_hold"] == {"at_s": 0.8, "duration_ms": 400, "median_ms": 250,
                                      "intervals": 4, "includes_last": True}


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
    assert "seam_timing_ms" not in result
    assert result["cycle_frames"] == 3 and result["duration_s"] == 0.263
    assert result["frames_at_s"] == [0, 0.1, 0.141]
    assert result["transient"]["box_px"] == [8, 8, 12, 12]
    assert "repeated_preview" not in result["transient"]  # First and last match, but are not adjacent.
    assert (await view({"url": url, "loop_boundary": True}))["frames_at_s"] == [0.141, 0, 0.1]


@pytest.mark.parametrize("extension", ["webp", "png"])
async def test_crop_scan_isolates_a_weaker_flash_and_reports_display_coordinates(fresh_user_dir, extension):
    from ComfyArt.api.mcp_tools.media import TOOLS

    path = fresh_user_dir / "output" / f"schedule.{extension}"
    path.parent.mkdir(parents=True, exist_ok=True)
    dark = Image.new("RGB", (80, 64), "black")
    bright, dim = dark.copy(), dark.copy()
    bright.paste("white", (0, 0, 20, 16))
    dim.paste("#777777", (52, 46, 56, 50))
    dark.save(path, save_all=True, append_images=[bright, dark, dim, dark],
              duration=[80, 80, 160, 80, 80], lossless=True)
    view = TOOLS["view_video"]["handler"]
    args = {"url": f"/api/view?filename=schedule.{extension}&type=output", "transient": True,
            "crop": {"x": 28, "y": 30, "width": 32, "height": 32}}
    assert (await view(args))["frames_at_s"][1] == 0.08  # Crop alone only changes the preview.
    focused = await view({**args, "scan_crop": True})
    assert focused["frames_at_s"][1] == 0.32
    assert focused["transient"]["scan_px"] == focused["crop_px"] == [28, 30, 60, 62]
    assert focused["transient"]["box_px"] == [52, 46, 56, 50]
    # Three decoded crops match despite different durations and changes elsewhere.
    assert focused["transient"]["repeated_preview"] == {"frames": 3, "first_s": 0, "last_s": 0.16}
    with pytest.raises(ValueError, match="scan_crop"):
        await view({**args, "transient": False, "scan_crop": True})


@pytest.mark.parametrize("extension", ["gif", "png", "webp"])
async def test_view_video_reviews_animation_clock(fresh_user_dir, extension):
    from ComfyArt.api.bot_media import animated_image
    from ComfyArt.api.mcp_tools.media import TOOLS

    colors = [(210, 35, 40), (30, 165, 70), (45, 65, 210)]
    frames = []
    for color in colors:
        frame = Image.new("RGBA", (64, 48))
        frame.paste(color, (32, 0, 64, 48))
        frames.append(frame)
    path = fresh_user_dir / "output" / f"cycle.{extension}"
    path.parent.mkdir(parents=True, exist_ok=True)
    durations = [10, 230, 110]
    if extension == "png":
        poster = Image.new("RGBA", frames[0].size, (245, 220, 25))
        poster.save(path, save_all=True, default_image=True, blend=1, append_images=frames,
                    duration=durations, loop=1)
    else:
        frames[0].save(path, save_all=True, append_images=frames[1:],
                       duration=durations, loop=1, lossless=True)

    times = [0, 0.099, 0.1, 0.3301]
    url = f"/api/view?filename={path.name}&type=output"
    result = await TOOLS["view_video"]["handler"]({"url": url, "at_s": times})
    assert result["cycle_frames"] == 3
    assert result["duration_s"] == 0.44
    inspect = TOOLS["view_video"]["handler"]
    if extension == "png":
        assert result["has_fallback_poster"] is True
        still_preview = await inspect({"url": url, "poster_only": True})
        assert still_preview["poster_only"] and "frames_at_s" not in still_preview
        with Image.open(io.BytesIO(base64.b64decode(still_preview["_images"][0]["data"]))) as cover:
            assert cover.getpixel((16, 24)) == pytest.approx((245, 220, 25), abs=4)
        with pytest.raises(ValueError, match="poster_only"):
            await inspect({"url": url, "poster_only": True, "at_s": [0]})
    else:
        assert "has_fallback_poster" not in result
        with pytest.raises(ValueError, match="poster_only"):
            await inspect({"url": url, "poster_only": True})
    assert result["play_count"] == (2 if extension == "gif" else 1)
    assert "seam_timing_ms" not in result
    seam = await TOOLS["view_video"]["handler"]({"url": url, "loop_boundary": True})
    assert seam["seam_timing_ms"] == {"first": 100, "last": 110, "median": 110}
    assert result["requested_at_s"] == times
    assert result["frames_at_s"] == [0, 0, 0.1, 0.33]
    assert result["source_px"] == [64, 48]
    preview, = result["_images"]
    assert preview["mime"] == "image/jpeg"
    with Image.open(io.BytesIO(base64.b64decode(preview["data"]))) as sheet:
        cell_w, cell_h = sheet.width // 2, sheet.height // 2
        for i, color in enumerate((colors[0], *colors)):
            x = i % 2 * cell_w + 3 * cell_w // 4
            y = i // 2 * cell_h + cell_h // 3
            assert sheet.getpixel((x - cell_w // 2, y)) == pytest.approx((229,) * 3, abs=4)
            assert sheet.getpixel((x, y)) == pytest.approx(color, abs=4)

    still = path.with_name(f"still.{extension}")
    frames[0].save(still)
    assert animated_image(str(still)) is None


async def test_gif_without_repeat_extension_uses_whole_cycle_for_timing(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    path = fresh_user_dir / "output" / "once.gif"
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = [Image.new("RGB", (16, 16), color) for color in (*COLORS, "white")]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=[40, 60, 500, 80, 100])
    result = await TOOLS["view_video"]["handler"]({
        "url": "/api/view?filename=once.gif&type=output", "loop_boundary": True,
    })
    assert result["play_count"] == 1
    assert result["seam_timing_ms"] == {"first": 40, "last": 100, "median": 80}


async def test_animation_matte_changes_visible_flash_without_changing_source(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    path = fresh_user_dir / "output" / "pulse.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    clear = Image.new("RGBA", (48, 32))
    ink = clear.copy()
    ink.paste("#112233", (12, 8, 36, 24))
    clear.save(path, save_all=True, append_images=[ink, clear], duration=80, loop=0)
    original = path.read_bytes()
    view = TOOLS["view_video"]["handler"]
    args = {"url": "/api/view?filename=pulse.png&type=output", "transient": True}
    dark = await view({**args, "matte": "#112233"})
    light = await view({**args, "matte": "#FFFfee"})
    assert dark["transient"]["score"] == 0 < light["transient"]["score"]
    assert light["preview_matte"] == "#ffffee"
    assert dark["frames_at_s"] == light["frames_at_s"] == [0, 0.08, 0.16]
    assert path.read_bytes() == original
    with pytest.raises(ValueError, match="matte"):
        await view({**args, "matte": "#1234"})


async def test_review_distinguishes_a_short_delivery_from_a_held_end_card(webp_review):
    view, url = webp_review
    args = {"url": url, "frames": 2, "start": 0.7}
    held = await view({**args, "end": 1})
    short = await view({**args, "end": 1.5})
    assert held["frames_at_s"] == short["frames_at_s"] == [0.6, 0.6]
    assert "clipped_range_s" not in held
    assert short["clipped_range_s"] == [0.7, 1]
    for start, end in [(1, 2), (1.2, 2), (0.4, 0.4), (0.7, 0.2), (-1, 1), (False, 1)]:
        with pytest.raises(ValueError, match="start"):
            await view({**args, "start": start, "end": end})

@pytest.mark.parametrize("ext", ["png", "webp"])
def test_animation_converts_profile_before_matte(tmp_path, ext):
    from ComfyArt.api.bot_media import animated_image

    cms = pytest.importorskip("PIL.ImageCms")
    # Swap the red and blue primary tags of a generated RGB profile.
    # The expected output is independent of the conversion under test.
    profile = cms.ImageCmsProfile(cms.createProfile("sRGB")).tobytes()
    profile = profile.replace(b"rXYZ", b"_XYZ").replace(b"bXYZ", b"rXYZ").replace(b"_XYZ", b"bXYZ")
    path = tmp_path / f"swapped.{ext}"
    first = Image.new("RGBA", (24, 16), (220, 50, 20, 128))
    second = Image.new("RGBA", first.size, (20, 50, 220, 255))
    first.save(path, save_all=True, append_images=[second], duration=100, lossless=True, icc_profile=profile)
    frames, _, _, info = animated_image(path, count=2, matte="#0a1420")
    assert info["preview_icc"] == "converted_to_srgb"
    assert frames[0][1].getpixel((0, 0)) == pytest.approx((15, 35, 126), abs=1)
    assert frames[1][1].getpixel((0, 0)) == pytest.approx((220, 50, 20), abs=1)


@pytest.mark.parametrize("ext", ["png", "webp"])
def test_animation_review_uses_display_coordinates(tmp_path, ext):
    from ComfyArt.api.bot_media import animated_image

    # The bottom right of the file appears at bottom left after a clockwise turn.
    path = tmp_path / f"sign.{ext}"
    base = Image.new("RGBA", (80, 48))
    flash = base.copy()
    flash.paste("black", (64, 32, 80, 48))
    exif = Image.Exif()
    exif[274] = 6
    base.save(path, save_all=True, append_images=[flash, base], exif=exif.tobytes(),
              duration=120, loop=0, lossless=True)
    frames, _, report, _ = animated_image(path, transient=True, scan_box=[0, 64, 16, 80])
    assert [at for at, _ in frames] == [0, .12, .24]
    assert [frame.size for _, frame in frames] == [(48, 80)] * 3
    assert [frame.getpixel((8, 72))[0] for _, frame in frames] == [229, 0, 229]
    assert report["score"] > 0 and report["scan_px"] == [0, 64, 16, 80]


@pytest.mark.parametrize("disposal", [0, 1, 2])
@pytest.mark.parametrize("mode", ["RGBA", "LA"])
def test_apng_translucent_patch_survives_sparse_review(tmp_path, disposal, mode):
    from ComfyArt.api.bot_media import animated_image

    base = Image.new("RGBA", (32, 16), (16, 32, 48, 255))
    flash = Image.new("RGBA", base.size)
    flash.paste((240, 96, 160, 128), (8, 4, 20, 12))
    tail = Image.new("RGBA", base.size)
    tail.paste((48, 240, 160, 128), (14, 4, 26, 12))
    if mode == "LA":
        # Keep the red channel as luminance and the original alpha.
        base, flash, tail = [Image.merge("LA", (im.getchannel("R"), im.getchannel("A")))
                             for im in (base, flash, tail)]
    path = tmp_path / "over.png"
    base.save(path, save_all=True, append_images=[flash, tail], duration=100,
              blend=[0, 1, 1], disposal=[0, disposal, 0])
    frames, _, _, _ = animated_image(path, at_s=[.1, .2])
    expected = [(128, 64, 104), [(88, 152, 132), (138, 235, 194), (32, 136, 104)][disposal]]
    if mode == "LA":
        expected = [(rgb[0],) * 3 for rgb in expected]
    assert [im.getpixel((16, 8)) for _, im in frames] == expected
    final = frames[1][1]
    sparse, _, _, _ = animated_image(path, at_s=[.2])
    assert sparse[0][1].tobytes() == final.tobytes()


def test_indexed_apng_blends_colors_after_rewind(tmp_path):
    from ComfyArt.api.bot_media import animated_image

    path = tmp_path / "palette.png"
    base = Image.new("P", (32, 16))
    base.putpalette([20, 40, 80, 244, 116, 30, 42, 200, 182, 0, 0, 0])
    flash, tail = base.copy(), base.copy()
    for layer, index, box in ((flash, 1, (8, 4, 20, 12)), (tail, 2, (14, 4, 26, 12))):
        layer.paste(3, (0, 0, *base.size))
        layer.paste(index, box)
    base.save(path, save_all=True, append_images=[flash, tail], duration=100,
              transparency=bytes([255, 128, 128, 0]), blend=[0, 1, 1], disposal=[0, 0, 0])
    frames, _, _, _ = animated_image(path, at_s=[0, .1, .2])
    assert [im.getpixel((16, 8)) for _, im in frames] == [(20, 40, 80), (132, 78, 55), (87, 139, 119)]
    sparse, _, _, _ = animated_image(path, at_s=[.2])
    assert sparse[0][1].tobytes() == frames[-1][1].tobytes()


def test_apng_fractional_frame_boundaries(tmp_path):
    from struct import pack
    from zlib import compress, crc32

    from ComfyArt.api.bot_media import animated_image

    # Pillow's writer rounds duration to integer ms. Encode 1/30 s directly.
    def chunk(tag, payload):
        return pack(">I", len(payload)) + tag + payload + pack(">I", crc32(tag + payload))

    data = bytearray(b"\x89PNG\r\n\x1a\n")
    data += chunk(b"IHDR", pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    data += chunk(b"acTL", pack(">II", 6, 0))
    for i in range(6):
        data += chunk(b"fcTL", pack(">IIIIIHHBB", max(0, 2 * i - 1), 1, 1, 0, 0, 1, 30, 0, 0))
        pixels = compress(bytes([0, i * 30, 0, 0]))
        data += chunk(b"fdAT", pack(">I", 2 * i) + pixels) if i else chunk(b"IDAT", pixels)
    path = tmp_path / "clock.png"
    path.write_bytes(data + chunk(b"IEND", b""))

    frames, _, _, _ = animated_image(path, at_s=[.099999999, .1, .100000001])
    assert [im.getpixel((0, 0))[0] for _, im in frames] == [60, 90, 90]
    with pytest.raises(ValueError, match="before the end"):
        animated_image(path, at_s=[.2])


@pytest.mark.parametrize("restore", [2, 3])
def test_gif_caption_survives_unspecified_disposal(tmp_path, restore):
    from PIL import GifImagePlugin

    from ComfyArt.api.bot_media import animated_image

    # Write independent patches so the encoder cannot flatten the caption
    # into the final frame or replace its zero disposal with an explicit one.
    def patch(size, index):
        im = Image.new("P", size, index)
        im.putpalette([0, 0, 0, 255, 255, 255, 255, 0, 0, 0, 0, 255])
        return im

    base = patch((16, 16), 1)
    dot = patch((1, 1), 3)
    caption = patch((4, 4), 2)
    data, _ = GifImagePlugin.getheader(base)
    for image, offset, disposal in [(base, (0, 0), 1), (dot, (0, 0), restore),
                                    (caption, (2, 2), 0), (dot, (9, 9), 1)]:
        data.extend(GifImagePlugin.getdata(image, offset=offset, duration=100, disposal=disposal))
    path = tmp_path / "caption.gif"
    path.write_bytes(b"".join(data) + b";")

    for options in ({"at_s": [0, .3]}, {"boundary": True}):
        frames, _, _, _ = animated_image(path, **options)
        last = dict(frames)[.3]
        assert last.getpixel((2, 2)) == (255, 0, 0)
        assert last.getpixel((9, 9)) == (0, 0, 255)
