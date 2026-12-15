"""#1444: exercise both test hosts' upload handler without starting a server."""
import json
from io import BytesIO
from types import SimpleNamespace

from mock_image_upload import upload_image


async def test_same_name_keeps_earlier_reference_and_reuses_matching_content(tmp_path):
    async def send(data, **fields):
        async def post():
            return dict(image=SimpleNamespace(filename="take.v1.png", file=BytesIO(data)),
                        subfolder="refs", **fields)
        response = await upload_image(SimpleNamespace(post=post), tmp_path)
        return json.loads(response.text)["name"]

    first = await send(b"first")
    second = await send(b"second", overwrite="false")
    assert first == "take.v1.png"
    assert second == "take.v1 (1).png"
    assert await send(b"second") == second
    assert await send(b"third") == "take.v1 (2).png"
    folder = tmp_path / "input" / "refs"
    assert (folder / first).read_bytes() == b"first"
    assert await send(b"replacement", overwrite="true") == first
    assert (folder / first).read_bytes() == b"replacement"
    assert (folder / second).read_bytes() == b"second"
