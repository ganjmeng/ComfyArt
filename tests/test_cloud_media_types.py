from io import BytesIO
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image

from ComfyArt.api import wavespeed

SIGNED_CDN = "https://cdn.example.invalid/result{}?signature=synthetic"
FTYP_MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isommp42"
FTYP_AVIF = b"\x00\x00\x00\x18ftypavif\x00\x00\x00\x00avifmif1"


def image_bytes(image_format):
    image = Image.new("RGB", (4, 4), "red")
    options = {}
    if image_format == "WEBP":
        options = dict(
            save_all=True, append_images=[Image.new("RGB", (4, 4), "blue")], duration=100
        )
    buffer = BytesIO()
    image.save(buffer, image_format, **options)
    return buffer.getvalue()


@pytest.mark.parametrize(("url_suffix", "content_type", "expected"), [
    ("", "application/octet-stream", ".webp"),
    (".png", "application/octet-stream", ".mp4"),
    (".png", "image/jpeg", ".jpg"),
    (".jpg", "image/png", ".png"),
])
async def test_output_ext_and_download_preserve_media(tmp_path, monkeypatch, url_suffix, content_type, expected):
    data = FTYP_MP4 if expected == ".mp4" else image_bytes(expected[1:].replace("jpg", "jpeg").upper())
    url = SIGNED_CDN.format(url_suffix)

    response = Mock(status=200, headers={"Content-Type": content_type}, read=AsyncMock(return_value=data))
    session = Mock()
    session.get.return_value = AsyncMock()
    session.get.return_value.__aenter__.return_value = response
    monkeypatch.setattr(wavespeed.folder_paths, "get_output_directory", lambda: str(tmp_path))
    result = await wavespeed._download(session, "media-regression", 0, url)
    session.get.assert_called_once_with(url)
    assert result["filename"].endswith(expected)
    assert (tmp_path / result["subfolder"] / result["filename"]).read_bytes() == data
    assert wavespeed.output_ext(url, data, content_type) == expected


def test_svg_gif_priority_and_non_mp4_ftyp():
    url = SIGNED_CDN.format(".png")
    assert wavespeed.output_ext(url, b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/gif") == ".svg"
    assert wavespeed.output_ext(url, b"GIF89a", "application/octet-stream") == ".gif"
    assert wavespeed.output_ext(url, FTYP_AVIF, "application/octet-stream") == ".png"
    assert wavespeed.output_ext(url, FTYP_MP4, "audio/mp4") == ".m4a"
    assert wavespeed.output_ext(url, b"RIFF0000WAVE") == ".png"
