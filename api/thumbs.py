import asyncio
import hashlib
import io
import os
import uuid

from aiohttp import web
from PIL import Image, ImageChops, ImageOps, ImageStat

from ._common import app_path, routes, view_path
from .bot_media import VIDEO_EXT, preview_transform, video_frames
from .svg_image import isolated_admit, read_limited

SIZES = (256, 512, 1024)
SKIP_FACTOR = 1.25
QUALITY = 85


def _size(max_edge: int) -> int:
    return next((s for s in SIZES if max_edge <= s), SIZES[-1])


def _thumbnail(im: Image.Image, size: int) -> Image.Image:
    # WebP previews carry no source profile. Preserve the original channels
    # through downsampling, then convert only the bounded pixels to sRGB.
    alpha = "A" in im.getbands() or "transparency" in im.info
    mode = "RGBA" if alpha else "RGB"
    source = {"L": "L", "LA": "L", "CMYK": "CMYK"}.get(im.mode, mode)
    transform = preview_transform(im.info.get("icc_profile"), source)
    if transform is not None:
        mode = "LA" if source == "L" and alpha else source
    if im.mode != mode:
        im = im.convert(mode)
    im.thumbnail((size, size), Image.LANCZOS)
    if transform is None:
        return im
    if mode == "LA":
        rgb = transform.apply(im.getchannel("L"))
        rgb.putalpha(im.getchannel("A"))
        return rgb
    return transform.apply(im)


def _small_webp(im: Image.Image) -> bytes:
    """Avoid chroma bleed on fine lettering without growing the smallest cache entry."""
    buf = io.BytesIO()
    im.save(buf, format="WEBP", quality=QUALITY)
    original = buf.getvalue()
    colors = im.getcolors(4096)
    if colors is None:
        return original

    # Few-color artwork can pick up thousands of edge colors during resizing.
    # Preserve alpha exactly. Only reduce the palette on opaque previews.
    candidate = im
    if len(colors) > 256:
        if im.mode == "RGBA" and im.getchannel("A").getextrema()[0] < 255:
            return original
        im = im.convert("RGB")
        candidate = im.quantize(method=Image.Quantize.MAXCOVERAGE).convert("RGB")

    compact = io.BytesIO()
    candidate.save(compact, format="WEBP", lossless=True, quality=QUALITY)
    if compact.tell() > len(original):
        return original
    if candidate is not im:
        def error(image):
            diff = ImageChops.difference(im, image)
            return sum(ImageStat.Stat(diff).sum), max(high for _, high in diff.getextrema())

        with Image.open(buf) as decoded:
            total, peak = error(decoded.convert("RGB"))
        new_total, new_peak = error(candidate)
        if new_total >= total or new_peak > peak:
            return original
    return compact.getvalue()


def thumb_for(url: str, max_edge: int) -> str:
    src = view_path(url)
    if src.lower().endswith(".svg"):
        return src
    size = _size(max_edge)
    video = src.lower().endswith(VIDEO_EXT)
    st = os.stat(src)
    small = not video and size == SIZES[0]
    version = "|display-v3" if video else ("|srgb-v2" if small else "|srgb-v1")
    if src.lower().endswith((".webm", ".mkv")):
        version = "|display-v4"
    key = hashlib.sha1(f"{src}|{st.st_size}|{st.st_mtime_ns}|{size}{version}".encode()).hexdigest()
    dest = app_path("thumbs", f"{key}.webp")
    if os.path.isfile(dest):
        return dest
    with (video_frames(src, 1)[0][0][1] if video else Image.open(src)) as im:
        if not video and not getattr(im, "is_animated", False) and max(im.size) <= size * SKIP_FACTOR:
            return src
        im = _thumbnail(ImageOps.exif_transpose(im), size)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        tmp = f"{dest}.{uuid.uuid4().hex[:8]}.tmp"
        if small:
            data = _small_webp(im)
            with open(tmp, "wb") as f:
                f.write(data)
        else:
            im.save(tmp, format="WEBP", quality=QUALITY)
    os.replace(tmp, dest)
    return dest


@routes.get("/comfyart/thumb")
async def thumb(request: web.Request) -> web.StreamResponse:
    url = request.query.get("url", "")
    max_edge = int(request.query.get("max", "256")) if request.query.get("max", "256").isdigit() else 256
    try:
        path = await asyncio.get_running_loop().run_in_executor(None, thumb_for, url, max_edge)
    except (ValueError, OSError):
        raise web.HTTPNotFound()
    headers = {"Cache-Control": "no-cache"}
    if path.endswith(".webp"):
        headers["Content-Type"] = "image/webp"
    elif path.lower().endswith(".svg"):
        # #826: never serve the SVG document as an image. Raster PNG, or 404 when the file is rejected.
        verdict = isolated_admit(read_limited(path))
        if verdict.status == "rejected" or not verdict.preview_png:
            raise web.HTTPNotFound(text=verdict.message, content_type="text/plain")
        return web.Response(body=verdict.preview_png, headers={
            **headers,
            "Content-Type": "image/png",
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "X-Content-Type-Options": "nosniff",
        })
    return web.FileResponse(path, headers=headers)
