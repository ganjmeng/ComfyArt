"""Exact allowlist shared by live and loopback planner transports."""

from base64 import b64decode
from hashlib import sha256


def inline_images(value):
    if isinstance(value, dict):
        if value.get("type") == "image_url":
            url = (value.get("image_url") or {}).get("url", "")
            prefix, delimiter, encoded = url.partition(",")
            if not delimiter or prefix not in {"data:image/jpeg;base64", "data:image/png;base64"}:
                raise ValueError("unapproved image representation")
            yield sha256(b64decode(encoded, validate=True)).hexdigest()
        elif value.get("type") == "input_image":
            raise ValueError("unexpected image part")
        else:
            for item in value.values():
                yield from inline_images(item)
    elif isinstance(value, list):
        for item in value:
            yield from inline_images(item)
    elif isinstance(value, str) and value.startswith("data:image/"):
        raise ValueError("unexpected inline image")

def inspect_planner_images(messages, allowed):
    sent = list(inline_images(messages))
    return sent, set(sent).issubset(allowed)
