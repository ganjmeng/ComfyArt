from __future__ import annotations

import io
import struct
from pathlib import Path

import pytest
from PIL import Image

from ComfyArt.api import thumbs


def _save(base, name, size):
    path = base / "output" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (200, 80, 40)).save(path)
    return f"/api/view?filename={name}&subfolder=&type=output"


async def test_large_image_gets_a_cached_webp_thumbnail(bot_client, fresh_user_dir):
    url = _save(fresh_user_dir, "big.png", (2000, 1000))
    res = await bot_client.get("/comfyart/thumb", params={"url": url, "max": "256"})
    assert res.status == 200 and res.headers["Content-Type"] == "image/webp"
    im = Image.open(io.BytesIO(await res.read()))
    assert im.format == "WEBP" and max(im.size) == 256
    path = thumbs.thumb_for(url, 256)
    assert path.startswith(str(fresh_user_dir / "user" / "__comfyart" / "thumbs"))
    assert thumbs.thumb_for(url, 200) == path


def test_thin_color_strokes_survive_small_thumbnail(fresh_user_dir):
    path = fresh_user_dir / "output" / "lines.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    art = Image.new("RGB", (1024, 768), "#f6f3dd")
    for x in range(64, 1000, 16):
        art.paste("#ed1017" if x % 32 == 0 else "#082cff", (x, 72, x + 4, 712))
    art.save(path)
    thumb = thumbs.thumb_for("/api/view?filename=lines.png&type=output", 256)
    art.thumbnail((256, 256), Image.LANCZOS)
    baseline = io.BytesIO()
    art.save(baseline, "WEBP", quality=thumbs.QUALITY)
    with Image.open(thumb) as preview:
        assert preview.convert("RGB").tobytes() == art.tobytes()
    assert Path(thumb).stat().st_size <= baseline.tell()


def test_linear_rgb_thumbnail_keeps_color_and_alpha(fresh_user_dir):
    cms = pytest.importorskip("PIL.ImageCms")
    # Keep sRGB primaries but set each tone curve to gamma 1 (linear light).
    profile = bytearray(cms.ImageCmsProfile(cms.createProfile("sRGB")).tobytes())
    for i in range(struct.unpack_from(">I", profile, 128)[0]):
        tag, offset = struct.unpack_from(">4sI", profile, 132 + i * 12)
        if tag in (b"rTRC", b"gTRC", b"bTRC"):
            struct.pack_into(">4sIII", profile, offset, b"para", 0, 0, 1 << 16)

    path = fresh_user_dir / "output" / "linear.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (640, 320), (64, 128, 192, 128)).save(path, icc_profile=bytes(profile))
    thumb = thumbs.thumb_for("/api/view?filename=linear.png&type=output", 256)
    with Image.open(thumb) as image:
        pixel = image.getpixel((128, 64))
        assert pixel[:3] == pytest.approx((137, 188, 225), abs=3)
        assert pixel[3] == 128 and "icc_profile" not in image.info


async def test_small_image_is_served_as_is(bot_client, fresh_user_dir):
    url = _save(fresh_user_dir, "small.png", (300, 200))
    assert thumbs.thumb_for(url, 256) == str(fresh_user_dir / "output" / "small.png")
    assert (await bot_client.get("/comfyart/thumb", params={"url": url})).status == 200


async def test_animated_image_gets_a_still_thumbnail(fresh_user_dir):
    path = fresh_user_dir / "output" / "anim.webp"
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = [Image.new("RGB", (100, 100), c) for c in ((255, 0, 0), (0, 0, 255))]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100)
    thumb = thumbs.thumb_for("/api/view?filename=anim.webp&type=output", 256)
    assert thumb != str(path)
    with Image.open(thumb) as im:
        assert not getattr(im, "is_animated", False) and im.getpixel((5, 5))[0] > 200 and im.getpixel((5, 5))[2] < 50


async def test_paths_outside_the_folder_are_not_found(bot_client, fresh_user_dir):
    (fresh_user_dir / "secret.png").write_bytes(b"x")
    res = await bot_client.get("/comfyart/thumb", params={"url": "/api/view?filename=secret.png&subfolder=..&type=output"})
    assert res.status == 404
    res = await bot_client.get("/comfyart/thumb", params={"url": "/api/view?filename=nope.png&type=output"})
    assert res.status == 404


async def test_svg_thumb_is_a_png_and_unreadable_files_are_not_found(bot_client, fresh_user_dir):
    """#826: the thumb route does not inline SVG. An empty drawing is a PNG failure card."""
    out = fresh_user_dir / "output"
    out.mkdir(parents=True, exist_ok=True)
    (out / "v.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"/>')
    (out / "bad.png").write_bytes(b"not an image")
    res = await bot_client.get("/comfyart/thumb", params={"url": "/api/view?filename=v.svg&type=output"})
    body = await res.read()
    assert res.status == 200 and res.headers["Content-Type"] == "image/png"
    assert body.startswith(b"\x89PNG") and b"<svg" not in body and b"<script" not in body
    assert res.headers["Content-Security-Policy"].startswith("sandbox;") and res.headers["X-Content-Type-Options"] == "nosniff"
    assert (await bot_client.get("/comfyart/thumb", params={"url": "/api/view?filename=bad.png&type=output"})).status == 404
