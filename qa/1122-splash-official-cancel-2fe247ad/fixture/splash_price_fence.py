"""One input-free exact pricing request. All supplier media requests are denied."""
from decimal import Decimal
import json
import os
from urllib.parse import urlsplit

import aiohttp
from ComfyArt.api import wavespeed
from quote_transport import ORIGIN, RAW_REQUEST, credential

MODEL = "wavespeed-ai/qwen-image-2.0/edit"
TARGET = {"model_id": MODEL, "input": {"size": "1080*1920", "images": ["ref-1"]}}
BALANCE = "/api/v3/balance"
MODELS = "/api/v3/models"
PRICE = "/api/v3/model/price"


def write_once(path, row):
    """Leave a durable reservation before forwarding the price lookup."""
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        json.dump(row, output, ensure_ascii=False)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


class SplashPriceFence:
    def __init__(self, monkeypatch, out, marker, *, official, case_sha, source_sha):
        assert __debug__ and not marker.exists()
        self.official = official
        local_base = wavespeed._base()
        local = urlsplit(local_base)
        assert local.scheme == "http" and local.hostname == "127.0.0.1"
        self.out, self.marker = out, marker
        self.case_sha, self.source_sha = case_sha, source_sha
        self.original_local_origin = local.netloc
        self.base = ORIGIN if official else local_base
        self.origin = urlsplit(self.base)
        self.key = credential() if official else None
        self.forward = aiohttp.ClientSession._request
        self.prices, self.events, self.attempts, self.denied = [], [], [], []
        # This marker precedes the only potential external side effect.
        monkeypatch.setenv("WAVESPEED_BASE_URL", self.base)

        async def fenced(session, method, url, *args, **kwargs):
            return await self.request(session, method, url, *args, **kwargs)

        monkeypatch.setattr(aiohttp.ClientSession, "_request", fenced)

    def record(self, event, **fields):
        row = {"event": event, **fields}
        self.events.append(row)
        with (self.out / "supplier-ledger.jsonl").open("a") as ledger:
            ledger.write(json.dumps(row, ensure_ascii=False) + "\n")

    def refuse(self, reason):
        self.denied.append(reason)
        self.record("denied", reason=reason)
        raise ValueError(reason)

    async def request(self, session, method, url, *args, **kwargs):
        addr = urlsplit(str(url))
        if (addr.scheme, addr.netloc) != (self.origin.scheme, self.origin.netloc):
            if (addr.scheme != "http" or addr.hostname != "127.0.0.1" or addr.username or addr.password
                    or addr.netloc == self.original_local_origin):
                self.refuse("Unexpected non-provider destination")
            kwargs.pop("proxy", None)
            kwargs["allow_redirects"] = False
            return await self.forward(session, method, url, *args, **kwargs)

        op = method.upper(), addr.path
        if addr.username or addr.password or addr.query or addr.fragment:
            self.refuse("Unexpected official URL credentials or parameters")
        if op not in {("GET", BALANCE), ("GET", MODELS), ("POST", PRICE)}:
            self.refuse("All supplier media operations are disabled in the Splash quote runner")
        if op == ("POST", PRICE):
            if self.attempts or self.marker.exists():
                self.refuse("Duplicate price lookup")
            if kwargs.get("json") != TARGET or kwargs.get("data") is not None:
                self.refuse("Unexpected exact quote shape")
            write_once(self.marker, {"event": "splash_price_attempt", "case_sha256": self.case_sha,
                                      "source_sha256": self.source_sha, "payload": TARGET})
            self.attempts.append("price")
        elif kwargs.get("json") is not None or kwargs.get("data") is not None:
            self.refuse("Unexpected request payload on provider read")

        kwargs["allow_redirects"] = False
        if self.official:
            kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
            kwargs["headers"] = {**(kwargs.get("headers") or {}), "Authorization": f"Bearer {self.key}"}
            forward = RAW_REQUEST
        else:
            forward = self.forward
        response = await forward(session, method, url, *args, **kwargs)
        if op == ("POST", PRICE):
            response.raise_for_status()
            price = Decimal(str(wavespeed._official_price_amount(await response.json(content_type=None))))
            assert price.is_finite() and price > 0
            proof = {"http": response.status, "model_id": MODEL, "input": TARGET["input"], "amount_usd": str(price)}
            self.prices.append(proof)
            self.record("price", **proof)
        else:
            self.record("catalog_get" if op == ("GET", MODELS) else "balance_get", http=response.status)
        return response

    async def balance(self):
        async with aiohttp.ClientSession() as session:
            async with session.get(self.base + BALANCE, timeout=20) as response:
                response.raise_for_status()
                body = await response.json(content_type=None)
        balance = Decimal(str(body["data"]["balance"]))
        assert balance.is_finite()
        return balance
