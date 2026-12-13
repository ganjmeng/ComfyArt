"""Serve selected public skill media pins locally without rewriting their URLs."""

import mimetypes
import os
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests/fixtures/skill_media"
RAW = "https://raw.githubusercontent.com/ganjmeng/ComfyArt"
THUMBNAIL_FILE = ROOT / "643/wash/thumbnail/cover.webp"
THUMBNAIL_URL = f"{RAW}/15e9bdad271dc2cb0ac1a1c8621927c161ca9299/643/wash/thumbnail/cover.webp"
STYLE_TRANSFER_URL = f"{RAW}/2109c085aa74c617cd34517f99626f357062c81c/637/wash/style-transfer/cover.webp"
POSTER_URL = f"{RAW}/3c9b87e7eae72164efdd1fe30e00f576144475f4/494/covers-v3/poster.webp"
POSTER_VIDEO_URL = f"{RAW}/1bbb3f208f18b26ef95c8d9f16efeea111c43ac7/494/wash/videos/poster.mp4"
PLAZA_MEDIA = {
    STYLE_TRANSFER_URL: FIXTURES / "style-transfer.webp",
    POSTER_URL: ROOT / "public/skills/poster/cover.webp",
}
YINGZAO_EXAMPLE_URL = f"{RAW}/b84ab51b402b2e2ef0102c5b97d7bca8f41ea0a1/812/wash/yingzao/examples/01.webp"
YINGZAO_MEDIA = {
    YINGZAO_EXAMPLE_URL: ROOT / "812/wash/yingzao/examples/01.webp",
    YINGZAO_EXAMPLE_URL.removesuffix("01.webp") + "02.webp": ROOT / "812/wash/yingzao/examples/02.webp",
}
MOTION_ROOT = f"{RAW}/bd043d4cff5019fc4117b5b2f3a33ae437015a28/569/wash/motion/templates"
POSTER_MOTION_URL = f"{MOTION_ROOT}/01-poster-animation.mp4"
FRAME_TRANSITION_URL = f"{MOTION_ROOT}/02-first-to-last-frame-animation.mp4"
MOTION_MEDIA = {
    POSTER_MOTION_URL: FIXTURES / "poster-motion.mp4",
    FRAME_TRANSITION_URL: FIXTURES / "frame-transition.mp4",
    f"{MOTION_ROOT}/01-poster-animation.webp": FIXTURES / "poster-motion.webp",
    f"{MOTION_ROOT}/02-first-to-last-frame-animation.webp": FIXTURES / "frame-transition.webp",
}


async def route_skill_media(page, fixtures):
    urls = re.compile("^(?:" + "|".join(re.escape(url) for url in fixtures) + ")$")

    async def serve(route):
        path = fixtures[route.request.url]
        body = path.read_bytes()
        content_type = mimetypes.guess_type(path)[0]
        headers = {"Access-Control-Allow-Origin": "*"}
        if content_type == "video/mp4":
            headers["Accept-Ranges"] = "bytes"
            byte_range = route.request.headers.get("range")
            if byte_range:
                match = re.fullmatch(r"bytes=(\d+)-(\d*)", byte_range)
                if match is not None:
                    start = int(match[1])
                    end = min(int(match[2] or len(body) - 1), len(body) - 1)
                    if start <= end:
                        headers["Content-Range"] = f"bytes {start}-{end}/{len(body)}"
                        return await route.fulfill(status=206, content_type=content_type, headers=headers,
                                                   body=body[start:end + 1])
                headers["Content-Range"] = f"bytes */{len(body)}"
                return await route.fulfill(status=416, headers=headers)
        await route.fulfill(content_type=content_type, headers=headers, body=body)

    await page.route(urls, serve)


async def assert_skill_image(image, url, dimensions):
    await image.scroll_into_view_if_needed(timeout=5000)
    assert await image.get_attribute("src") == url
    decoded = await image.evaluate("async img => { await img.decode(); return [img.naturalWidth, img.naturalHeight]; }")
    assert tuple(decoded) == dimensions, f"image natural size {tuple(decoded)}, expected {dimensions}"


async def capture_skill_media(locator, name):
    if destination := os.environ.get("SKILL_MEDIA_SHOTS"):
        directory = Path(destination)
        directory.mkdir(parents=True, exist_ok=True)
        await locator.screenshot(path=directory / f"{name}.png")
