"""Allow one official price request. All media supplier routes are forbidden."""

from decimal import Decimal
import json
import os
from pathlib import Path
import shlex
from urllib.parse import urlsplit

import aiohttp

from ComfyArt.api import wavespeed

ORIGIN = "https://api.wavespeed.ai"
MODEL = "openai/gpt-image-2.6-sunburst/edit"
EXPECTED = {"model_id": MODEL, "input": {"resolution": "2k", "aspect_ratio": "3:4", "images": ["ref-1"]}}
RAW_REQUEST = aiohttp.ClientSession._request


def get_credential():
    path = Path(os.environ["STUDIO_AUTH_FILE"])
    stat = path.stat()
    assert stat.st_uid == os.getuid() and stat.st_mode & 0o077 == 0
    for line in path.read_text().splitlines():
        name, delimiter, assignment = line.strip().removeprefix("export ").partition("=")
        if delimiter and name.strip() == "WAVESPEED_API_KEY":
            [key] = shlex.split(assignment, comments=True)
            assert key
            return key
    raise ValueError("Missing WaveSpeed credential in protected file")


class OfficialQuote:
    def __init__(self, monkeypatch):
        self.key = get_credential()
        self.price = None
        self.requests = []
        self.rejected_operations = []
        self.delegate = aiohttp.ClientSession._request
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)
        async def request(session, method, url, *args, **kwargs):
            return await self.request(session, method, url, *args, **kwargs)

        monkeypatch.setattr(aiohttp.ClientSession, "_request", request)

    async def request(self, session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if address.hostname != "api.wavespeed.ai":
            return await self.delegate(session, method, url, *args, **kwargs)
        assert address.scheme == "https" and address.netloc == "api.wavespeed.ai"
        assert not address.query and not address.fragment
        method = method.upper()
        path = address.path
        body = kwargs.get("json")
        if body is None and kwargs.get("data") is not None:
            body = json.loads(kwargs["data"])
        allowed_get = method == "GET" and path in {"/api/v3/models", "/api/v3/balance"} and body is None
        allowed_price = method == "POST" and path == "/api/v3/model/price" and body == EXPECTED and self.price is None
        if not (allowed_get or allowed_price):
            self.rejected_operations.append({"method": method, "path": path})
            raise AssertionError("Official quote boundary rejected an unexpected provider request")
        kwargs["allow_redirects"] = False
        kwargs["headers"] = {**(kwargs.get("headers") or {}), "Authorization": "Bearer " + self.key}
        kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
        response = await RAW_REQUEST(session, method, url, *args, **kwargs)
        self.requests.append({"method": method, "path": path, "status": response.status})
        if allowed_price:
            response.raise_for_status()
            self.price = Decimal(str(wavespeed._official_price_amount(await response.json(content_type=None))))
            assert self.price.is_finite() and self.price > 0
        return response

    async def balance(self):
        async with aiohttp.ClientSession() as session:
            async with session.get(ORIGIN + "/api/v3/balance") as response:
                response.raise_for_status()
                value = Decimal(str((await response.json())["data"]["balance"]))
                assert value.is_finite() and value >= 0
                return value

    def tally(self):
        return [sum(row["path"] == "/api/v3/model/price" for row in self.requests), 0, 0]
