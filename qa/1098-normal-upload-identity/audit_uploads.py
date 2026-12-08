"""Exercise an actual isolated ComfyUI upload endpoint with ordinary uploads."""

import asyncio
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlencode

import aiohttp


M21_SHA = "cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb"


def ref_url(ref):
    return "/api/view?" + urlencode({"filename": ref["name"], "subfolder": ref["subfolder"], "type": ref["type"]})


async def run():
    source = Path(os.environ["M21_SOURCE"]).read_bytes()
    assert hashlib.sha256(source).hexdigest() == M21_SHA
    root = Path(os.environ["QA_WORK"])
    here = Path(__file__).resolve().parent
    fixtures = [("video", "frozen-original", "M21.mp4", "video/mp4", source),
                ("video", "same-name-alternate", "M21.mp4", "video/mp4", (root / "alternate.mp4").read_bytes()),
                ("video", "same-content-repeat", "M21.mp4", "video/mp4", source),
                ("image", "primary", "style.png", "image/png", (here / "controls/primary-control.png").read_bytes()),
                ("image", "corroborating", "style.png", "image/png", (here / "controls/corroborating-control.png").read_bytes())]
    async with aiohttp.ClientSession(base_url=os.environ["QA_HOST"]) as session:
        rows = {}
        for role, label, name, mime, data in fixtures:
            form = aiohttp.FormData()
            form.add_field("image", data, filename=name, content_type=mime)
            form.add_field("subfolder", "comfyart")
            form.add_field("type", "input")
            async with session.post("/api/upload/image", data=form) as response:
                assert response.status == 200, await response.text()
                response_data = await response.json()
            rows[label] = {"type": role, "asset": {key: response_data[key] for key in ("name", "subfolder", "type")},
                           "content_sha256": hashlib.sha256(data).hexdigest()}

        assert rows["frozen-original"]["asset"] == rows["same-content-repeat"]["asset"]
        assert rows["frozen-original"]["asset"] != rows["same-name-alternate"]["asset"]
        assert rows["primary"]["asset"] != rows["corroborating"]["asset"]
        for row in rows.values():
            row["view"] = ref_url(row["asset"])
            async with session.get(row["view"]) as downloaded:
                assert downloaded.status == 200
                assert hashlib.sha256(await downloaded.read()).hexdigest() == row["content_sha256"]

    Path(os.environ["UPLOAD_RECEIPT"]).write_text(json.dumps({
        "scope": "actual ordinary ComfyUI multipart upload and local view",
        "overwrite_field_sent": False, "records": rows, "external_requests": 0,
    }, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    asyncio.run(run())
