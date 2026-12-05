"""Synthetic WaveSpeed images and request echoes for local HTTP fixtures."""

import io
import re
from math import gcd

from PIL import Image


_PIXEL_SIZE = re.compile(r"([1-9][0-9]*)\s*[*x×]\s*([1-9][0-9]*)", re.IGNORECASE)
_ASPECT_RATIO = re.compile(r"([1-9][0-9]*):([1-9][0-9]*)")
_TIER_PIXELS = {"1k": 1024, "2k": 2048, "4k": 4096}


def pixel_pair(payload: dict) -> tuple[int, int] | None:
    size = _PIXEL_SIZE.fullmatch(str(payload.get("size", "")))
    if size:
        width, height = size.groups()
        return int(width), int(height)
    width, height = payload.get("width"), payload.get("height")
    if type(width) is int and type(height) is int and width > 0 and height > 0:
        return width, height
    return None


def requested_image(model: str, payload: dict) -> dict:
    """Echo the provider POST without substituting the dimensions of the result."""
    width, height = pixel_pair(payload) or (None, None)
    ratio = payload.get("aspect_ratio") or payload.get("ratio")
    if not ratio and width is not None and height is not None:
        divisor = gcd(width, height)
        ratio = f"{width // divisor}:{height // divisor}"
    count = next((payload[key] for key in ("count", "n", "num_images", "number_of_images") if key in payload), None)
    return {"width": width, "height": height, "ratio": ratio, "count": count, "model": model}


def result_pixels(payload: dict, *, fallback: tuple[int, int] = (512, 512)) -> tuple[int, int]:
    """Use synthetic tier dimensions when only a ratio and a tier were sent."""
    exact = pixel_pair(payload)
    if exact is not None:
        return exact
    ratio = _ASPECT_RATIO.fullmatch(str(payload.get("aspect_ratio") or payload.get("ratio") or ""))
    if not ratio:
        return fallback
    width, height = map(int, ratio.groups())
    edge = _TIER_PIXELS.get(str(payload.get("resolution", "")).lower(), 1024)
    long_side = max(width, height)
    return max(1, round(edge * width / long_side)), max(1, round(edge * height / long_side))


def result_png(payload: dict) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", result_pixels(payload), (220, 30, 30)).save(buffer, "PNG")
    return buffer.getvalue()


def assert_provider_canvas(payload: dict, width: int, height: int) -> None:
    """Require exact pixels or a matching aspect ratio and explicit resolution tier."""
    exact = pixel_pair(payload)
    if exact is not None:
        assert exact == (width, height), payload
        return
    ratio = _ASPECT_RATIO.fullmatch(str(payload.get("aspect_ratio") or payload.get("ratio") or ""))
    assert ratio is not None, f"provider request has no valid pixel size or aspect ratio: {payload}"
    horizontal, vertical = map(int, ratio.groups())
    assert abs((horizontal / vertical) / (width / height) - 1) < 0.02, payload
    long_side = max(width, height)
    expected_tier = "1k" if long_side <= 1024 else "2k" if long_side <= 2048 else "4k"
    assert payload.get("resolution") == expected_tier, payload
