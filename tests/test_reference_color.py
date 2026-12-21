import base64
import io
import struct

import pytest
from PIL import Image

from ComfyArt.api.bot_media import planner_jpeg
from ComfyArt.api.thumbs import thumb_for


def _swapped_primaries():
    """An RGB profile with the red and green primaries interchanged, built offline."""
    cms = pytest.importorskip("PIL.ImageCms")
    profile = bytearray(cms.ImageCmsProfile(cms.createProfile("sRGB")).tobytes())
    count, = struct.unpack_from(">I", profile, 128)
    tags = {bytes(profile[i:i+4]): i + 4 for i in range(132, 132 + 12 * count, 12)}
    r, g = tags[b"rXYZ"], tags[b"gXYZ"]
    profile[r:r+8], profile[g:g+8] = profile[g:g+8], profile[r:r+8]
    return bytes(profile)


@pytest.mark.parametrize("ext,alpha", [("jpg", 255), ("png", 128)])
def test_reference_previews_use_display_colors(fresh_user_dir, ext, alpha):
    path = fresh_user_dir / "output" / f"study.{ext}"
    path.parent.mkdir(exist_ok=True)
    source = Image.new("RGBA", (480, 360), (210, 62, 37, alpha))
    exif = Image.Exif()
    exif[274] = 6
    if ext == "jpg":
        source = source.convert("RGB")
    source.save(path, icc_profile=_swapped_primaries(), exif=exif, quality=100)
    original = path.read_bytes()
    planned = planner_jpeg(original)
    target = (62, 210, 37)
    with Image.open(io.BytesIO(base64.b64decode(planned["data"]))) as preview:
        assert preview.size == (360, 480)
        matte = tuple(round((v * alpha + 229 * (255 - alpha)) / 255) for v in target)
        assert preview.getpixel((100, 100)) == pytest.approx(matte, abs=6)
        assert not preview.info.get("icc_profile")
    with Image.open(thumb_for(f"/api/view?filename={path.name}&type=output", 256)) as thumb:
        assert thumb.size == (192, 256)
        assert thumb.convert("RGBA").getpixel((96, 128)) == pytest.approx((*target, alpha), abs=6)
        assert not thumb.info.get("icc_profile")
    assert path.read_bytes() == original


def test_unreadable_profile_keeps_the_ordinary_preview():
    def encode(profile):
        buf = io.BytesIO()
        Image.new("RGB", (80, 60), "#2f7a86").save(buf, "PNG", icc_profile=profile)
        return planner_jpeg(buf.getvalue())

    assert encode(b"not an ICC profile") == encode(None)


def test_delivery_converts_before_white_matte_and_jpeg_encoding():
    from ComfyArt.api.image_delivery import audit_cover_file, flatten_opaque

    profile = _swapped_primaries()
    buf = io.BytesIO()
    Image.new("RGBA", (480, 360), (210, 62, 37, 128)).save(buf, "PNG", icc_profile=profile)
    with Image.open(io.BytesIO(flatten_opaque(buf.getvalue()))) as flat:
        assert flat.mode == "RGB"
        assert flat.getpixel((0, 0)) == pytest.approx((158, 232, 146), abs=3)
    buf = io.BytesIO()
    Image.new("RGB", (480, 360), (210, 62, 37)).save(buf, "PNG", icc_profile=profile)
    source = buf.getvalue()
    assert flatten_opaque(source) == source
    fitted = audit_cover_file(source, (240, 180), save_format="JPEG")["fitted"]
    with Image.open(io.BytesIO(fitted)) as cover:
        assert cover.size == (240, 180)
        assert cover.getpixel((120, 90)) == pytest.approx((62, 210, 37), abs=6)


def test_color_control_uses_visible_oriented_reference():
    from ComfyArt.api.refprep import process_bytes

    exif = Image.Exif()
    exif[274] = 6
    profile = _swapped_primaries()
    outputs = []
    for hidden in ("#00ff00", "#000000"):
        img = Image.new("RGBA", (384, 256), hidden)
        img.putalpha(0)
        img.paste((210, 62, 37, 255), (0, 0, 192, 256))
        buf = io.BytesIO()
        img.save(buf, "PNG", icc_profile=profile, exif=exif)
        outputs.append(process_bytes(buf.getvalue(), "color", res=384))
    assert outputs[0] == outputs[1]
    with Image.open(io.BytesIO(outputs[0])) as control:
        assert control.size == (256, 384)
        assert control.getpixel((64, 64)) == pytest.approx((62, 210, 37), abs=3)
        assert control.getpixel((64, 320)) == (229, 229, 229)
        assert not control.info.get("icc_profile")


@pytest.mark.parametrize(
    "mode,key,visible,expected",
    [
        ("RGB", (12, 34, 56), (12, 34, 57), (12, 34, 57)),
        ("L", 0, 73, (73, 73, 73)),
        ("1", 255, 0, (0, 0, 0)),
    ],
)
def test_delivery_flattens_png_transparency_key(mode, key, visible, expected):
    from ComfyArt.api.image_delivery import flatten_opaque

    source = Image.new(mode, (2, 1), key)
    source.putpixel((1, 0), visible)
    buf = io.BytesIO()
    source.save(buf, "PNG", transparency=key)

    with Image.open(io.BytesIO(flatten_opaque(buf.getvalue()))) as flat:
        assert flat.format == "PNG"
        assert flat.mode == "RGB"
        assert "transparency" not in flat.info
        assert flat.getpixel((0, 0)) == (255, 255, 255)
        assert flat.getpixel((1, 0)) == expected


@pytest.mark.parametrize("path", ["canny", "pose_fallback", "pose"])
def test_structure_control_uses_visible_oriented_reference(path):
    from ComfyArt.api import refprep

    exif = Image.Exif()
    exif[274] = 6

    def encode(image, **options):
        buf = io.BytesIO()
        image.save(buf, "PNG", **options)
        return buf.getvalue()

    def preprocess(data):
        if path == "pose":
            return refprep.scale_fit(data, res=61)
        mode = refprep.POSE_FALLBACK if path == "pose_fallback" else path
        return refprep.process_image(data, mode, res=61)

    for hidden in [(12, 29, 43, 0), (252, 225, 171, 0)]:
        upright = Image.new("RGBA", (49, 83), hidden)
        upright.paste((12, 29, 43, 255), (8, 12, 18, 66))
        upright.paste((112, 64, 24, 128), (18, 45, 38, 66))
        stored = upright.transpose(Image.Transpose.ROTATE_90)
        actual = preprocess(encode(stored, exif=exif))

        matte = Image.new("RGBA", upright.size, "#e5e5e5")
        visible = Image.alpha_composite(matte, upright).convert("RGB")
        expected = preprocess(encode(visible))
        assert actual.mode == expected.mode == "RGB"
        assert actual.size == expected.size == (36, 61)
        assert actual.tobytes() == expected.tobytes()


@pytest.mark.parametrize("mode", ["RGB", "P", "RGBA"])
def test_cover_downscale_preserves_png_transparency_and_edge_colors(mode):
    from ComfyArt.api.image_delivery import audit_cover_file

    size, target = (36, 24), (12, 8)
    key = (0, 255, 0)
    colors = [(238, 37, 19), (28, 61, 231)]
    indexed = Image.new("P", size)
    indexed.putpalette([*key, *colors[0], *colors[1]])
    rgba = Image.new("RGBA", size, (255, 0, 255, 0))
    for index, (box, color) in enumerate(
        zip([(7, 3, 9, 20), (10, 5, 14, 17)], colors), start=1
    ):
        indexed.paste(index, box)
        rgba.paste((*color, 255), box)

    images = {"RGB": indexed.convert("RGB"), "P": indexed, "RGBA": rgba}
    options = {"RGB": {"transparency": key}, "P": {"transparency": 0}}
    buf = io.BytesIO()
    images[mode].save(buf, "PNG", **options.get(mode, {}))

    expected = rgba.resize(target, Image.Resampling.LANCZOS)
    expected_alpha = expected.getchannel("A").tobytes()
    assert any(0 < alpha < 255 for alpha in expected_alpha)

    result = audit_cover_file(buf.getvalue(), target)
    assert result["match"]
    with Image.open(io.BytesIO(result["fitted"])) as fitted:
        actual = fitted.convert("RGBA")
    assert actual.size == target
    assert actual.getchannel("A").tobytes() == expected_alpha
    assert actual.convert("RGBa").tobytes() == expected.convert("RGBa").tobytes()
