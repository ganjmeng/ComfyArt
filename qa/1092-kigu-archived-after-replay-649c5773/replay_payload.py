"""Only offer a checked archived JPEG in the credential-free loopback mode."""
from hashlib import sha256
import json
import os


def archived_jpeg(fixture):
    assert os.environ["KIGU_RAW_REPLAY"] == os.environ["GATE"] == "1"
    assert os.environ["KIGU_AFTER_MODE"] == "simulate-release"
    assert not ({"SONA_AUTH_FILE", "KIGU_AUTH_FILE", "DEEPSEEK_API_KEY", "HTTPS_PROXY"} & os.environ.keys())
    pin = json.loads((fixture / "archived-media.json").read_text())["supplier"]
    raw = (fixture / "archived-supplier-original.jpg").read_bytes()
    assert sha256(raw).hexdigest() == pin["sha256"] and len(raw) == pin["bytes"]
    return raw, pin["upstream_content_type"]
