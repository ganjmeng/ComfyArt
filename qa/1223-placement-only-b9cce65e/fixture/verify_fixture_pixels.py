import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
from struct import unpack_from

from PIL import Image


def verify_png(path):
    original = path.read_bytes()
    assert original.startswith(b"\x89PNG\r\n\x1a\n")
    position = 8
    kept = [original[:position]]
    removed = []
    while position < len(original):
        length, chunk_type = unpack_from(">I4s", original, position)
        end = position + length + 12
        assert end <= len(original)
        if chunk_type == b"caBX":
            removed.append(length)
        else:
            kept.append(original[position:end])
        position = end
    assert removed
    fixture = b"".join(kept)
    with Image.open(BytesIO(original)) as raw, Image.open(BytesIO(fixture)) as replay:
        assert (raw.mode, raw.size) == (replay.mode, replay.size)
        assert raw.tobytes() == replay.tobytes()
        return {
            "name": path.name,
            "original_sha256": hashlib.sha256(original).hexdigest(),
            "fixture_sha256": hashlib.sha256(fixture).hexdigest(),
            "pixel_sha256": hashlib.sha256(raw.tobytes()).hexdigest(),
            "dimensions": raw.size,
            "mode": raw.mode,
            "removed_caBX_payload_bytes": removed,
            "identical_decoded_pixels": True,
        }


parser = argparse.ArgumentParser()
parser.add_argument("png", nargs=2, type=Path)
print(json.dumps([verify_png(path) for path in parser.parse_args().png], indent=2))
