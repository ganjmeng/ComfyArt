"""Confirm the pinned SONA PNG is classified and received by the real downloader."""

import asyncio
import hashlib
import io
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import conftest  # noqa: F401  # Install the test host before importing its API.
import folder_paths
from PIL import Image

from ComfyArt.api import svg_image, wavespeed


async def probe(path: Path) -> dict:
    body = path.read_bytes()
    with Image.open(io.BytesIO(body)) as image:
        result = {"format": image.format, "pixels": image.size, "mode": image.mode}
        image.verify()

    class Download:
        headers = {"Content-Type": "image/png"}
        status = 200

        def get(self, _url):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def read(self):
            return body

    url = "https://fixture.invalid/anchor.png"
    result.update(bytes=len(body), sha256=hashlib.sha256(body).hexdigest(),
                  svg_marker_offset=body.lower().find(b"<svg"),
                  svg_detected=svg_image.looks_like_svg(body, "image/png", url),
                  selected_extension=wavespeed.output_ext(url, body, "image/png"))
    with TemporaryDirectory() as sandbox:
        folder_paths.STATE["base"] = Path(sandbox)
        try:
            receipt = await wavespeed._download(Download(), "sona-fixture", 0, url)
        except wavespeed.WaveSpeedError as error:
            result["download_error_kind"] = error.kind
        else:
            saved = Path(sandbox) / "output" / receipt["subfolder"] / receipt["filename"]
            result["receipt"] = receipt
            result["same_bytes"] = saved.read_bytes() == body
    return result


if __name__ == "__main__":
    source, expected = sys.argv[1:]
    observed = asyncio.run(probe(Path(source)))
    print(json.dumps(observed, indent=2))
    assert observed["format"] == "PNG" and observed["pixels"] == (2048, 1536)
    assert observed["svg_marker_offset"] == 305
    if expected == "raster":
        assert observed["same_bytes"] and not observed["svg_detected"]
        assert observed["selected_extension"] == ".png"
    else:
        assert expected == "rejected" and observed["svg_detected"]
        assert observed["download_error_kind"] == "svgRejected"
