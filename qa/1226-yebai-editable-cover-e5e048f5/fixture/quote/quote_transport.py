"""Network boundary for pricing an exact SONA plan with no upstream media."""
from decimal import Decimal
import json
import os
from pathlib import Path
import shlex
from urllib.parse import urlsplit

import aiohttp

from ComfyArt.api import wavespeed

ORIGIN = "https://api.wavespeed.ai"
MODELS = "/api/v3/models"
BALANCE = "/api/v3/balance"
PRICE = "/api/v3/model/price"
RAW_REQUEST = aiohttp.ClientSession._request


def credential():
    path = Path(os.environ["SONA_AUTH_FILE"])
    stat = path.stat()
    assert stat.st_uid == os.getuid() and stat.st_mode & 0o077 == 0
    for line in path.read_text().splitlines():
        name, separator, value = line.strip().removeprefix("export ").partition("=")
        if separator and name.strip() == "WAVESPEED_API_KEY":
            [key] = shlex.split(value, comments=True)
            assert key
            return key
    raise ValueError("Shared auth file has no WaveSpeed assignment")


class QuoteFence:
    def __init__(self, out, origin, *, official, model, ratio, refs):
        self.out = out
        self.origin = urlsplit(origin)
        if official:
            assert origin == ORIGIN
        else:
            assert self.origin.scheme == "http" and self.origin.hostname == "127.0.0.1"
        self.key = credential() if official else None
        self.model = model
        self.expected = {"aspect_ratio": ratio, "resolution": "2k"}
        if refs:
            self.expected["images"] = ["ref-1"]
        self.prices, self.blocked = [], []

    def record(self, kind, **fields):
        with (self.out / "supplier-ledger.jsonl").open("a") as file:
            file.write(json.dumps({"kind": kind, **fields}, ensure_ascii=False) + "\n")

    def install(self, monkeypatch):
        fallback = aiohttp.ClientSession._request
        forward = RAW_REQUEST if self.key else fallback

        async def request(session, method, url, *args, **kwargs):
            address = urlsplit(str(url))
            verb, path = method.upper(), address.path
            kwargs["allow_redirects"] = False
            if (address.scheme, address.netloc) != (self.origin.scheme, self.origin.netloc):
                return await fallback(session, method, url, *args, **kwargs)
            assert not address.query and not address.fragment and not address.username
            if self.key:
                kwargs["headers"] = {**(kwargs.get("headers") or {}), "Authorization": f"Bearer {self.key}"}
                kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
            if verb == "GET" and path in (MODELS, BALANCE):
                assert kwargs.get("data") is None and kwargs.get("json") is None
                response = await forward(session, method, url, *args, **kwargs)
                self.record("catalog_get" if path == MODELS else "balance_get", http=response.status)
                return response
            if verb == "POST" and path == PRICE:
                body = kwargs.get("json")
                assert isinstance(body, dict) and set(body) == {"model_id", "input"}
                if body["model_id"] != self.model:
                    self.record("rejected_price_model", observed_model=body["model_id"], expected_model=self.model)
                assert body["model_id"] == self.model
                assert body["input"] in (self.expected, {**self.expected, "quality": "medium"}), (
                    "Only exact model tier and reference count placeholders may be priced"
                )
                response = await forward(session, method, url, *args, **kwargs)
                response.raise_for_status()
                value = wavespeed._official_price_amount(await response.json(content_type=None))
                price = Decimal(str(value))
                assert price.is_finite() and price > 0
                self.prices.append({"model": self.model, "parameters": body["input"], "amount_usd": str(price),
                                    "http": response.status})
                self.record("price", **self.prices[-1])
                return response
            self.blocked.append({"method": verb, "path": path})
            self.record("blocked", method=verb, path=path)
            raise AssertionError("This network fence does not forward any media operation")

        monkeypatch.setattr(aiohttp.ClientSession, "_request", request)
