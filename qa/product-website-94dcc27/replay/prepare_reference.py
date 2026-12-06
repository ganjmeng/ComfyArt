"""Check the archived Lovart PNG and derive the exact same raster for the positive mock."""
from hashlib import sha256
from pathlib import Path
import sys

from PIL import Image

raw, output = (Path(arg) for arg in sys.argv[1:])
assert sha256(raw.read_bytes()).hexdigest() == "5f4cc67609850ade30df2bea24ef57e2178cbcc23e9fbe2f69ca80f22ac850e2"
with Image.open(raw) as original:
    assert original.size == (2048, 1536) and original.mode == "RGB"
    pixels = original.tobytes()
    image = Image.frombytes("RGB", original.size, pixels)
    image.save(output, compress_level=4)
    assert Image.open(output).tobytes() == pixels
