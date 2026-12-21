"""Color management for derivatives whose encoders discard the source profile."""
import io

from PIL import Image


def srgb_pixels(image: Image.Image, *, preview_edge: int | None = None) -> Image.Image:
    """Normalize tagged pixels before compositing. The caller owns the decoded image.

    Preview callers can shrink it in place before running LittleCMS. Untagged
    images and unsupported profiles keep the existing Pillow conversion path.
    """
    profile = image.info.get("icc_profile")
    if not isinstance(profile, bytes) or not 0 < len(profile) <= 4 * 1024 * 1024:
        return image
    try:
        from PIL import ImageCms
    except ImportError:  # Pillow can be built without LittleCMS
        return image

    mode = {"P": "RGB", "RGBA": "RGB", "LA": "L"}.get(image.mode, image.mode)
    if mode not in ("L", "CMYK", "RGB"):
        return image
    try:
        transform = ImageCms.buildTransform(
            ImageCms.ImageCmsProfile(io.BytesIO(profile)), ImageCms.createProfile("sRGB"), mode, "RGB",
        )
        alpha = "A" in image.getbands() or "transparency" in image.info
        # Resolve palette/color keys before resampling to avoid hidden RGB bleeding into edges.
        if alpha and "A" not in image.getbands():
            image = image.convert("LA" if mode == "L" else "RGBA")
        if preview_edge:
            image.thumbnail((preview_edge, preview_edge), Image.Resampling.LANCZOS)
        rgb = ImageCms.applyTransform(image if image.mode == mode else image.convert(mode), transform)
    except (ImageCms.PyCMSError, OSError, ValueError, TypeError):
        return image
    if alpha:
        rgb.putalpha(image.getchannel("A"))
    # Consumers apply EXIF orientation independently. Never reuse the input ICC tag.
    rgb.info.pop("icc_profile", None)
    if "exif" in image.info:
        rgb.info["exif"] = image.info["exif"]
    return rgb


def reference_pixels(image: Image.Image, edge: int) -> Image.Image:
    """One visible reference for the planner and image-edit color controls."""
    image = srgb_pixels(image, preview_edge=edge)
    if "A" not in image.getbands() and "transparency" not in image.info:
        return image
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    matte = Image.new("RGB", image.size, "#e5e5e5")
    matte.paste(rgba, mask=rgba)
    if "exif" in image.info:
        matte.info["exif"] = image.info["exif"]
    return matte
