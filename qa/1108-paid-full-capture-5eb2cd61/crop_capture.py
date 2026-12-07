"""Reproduce the measured local 3:4 crop from the archived full capture."""
from hashlib import file_digest
from pathlib import Path
import sys

from PIL import Image

EXPECTED_ORIGINAL = "5b4591a6d9eb72e5a1fec5532f8c003ac3ccdf7f7a524a48e4b488c4b31dac38"
PIXEL_BOX = (226, 0, 2254, 2704)

source = Path(sys.argv[1])
output = Path(sys.argv[2])
with source.open("rb") as stream:
    assert file_digest(stream, "sha256").hexdigest() == EXPECTED_ORIGINAL
with Image.open(source) as original:
    assert original.format == "PNG" and original.size == (2480, 3312)
    with original.crop(PIXEL_BOX) as portrait:
        width, height = portrait.size
        assert 4 * width == 3 * height and width >= 1536 and height >= 2048
        with output.open("xb") as stream:
            portrait.save(stream, format="PNG")
