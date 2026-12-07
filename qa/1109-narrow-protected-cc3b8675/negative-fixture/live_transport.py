"""One SONA spec edit, bound to the canceled official quote before Start."""

import asyncio
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import aiohttp
from PIL import Image

from ComfyArt.api import wavespeed
from quote_transport import BALANCE, MODELS, ORIGIN, PRICE, RAW_REQUEST, credential


MODEL = "openai/gpt-image-2.6-flare/edit"
TIER = {"resolution": "2k", "aspect_ratio": "16:9", "images": ["ref-1"]}
TASK_ID = re.compile(r"[A-Za-z0-9_-]+\Z")


class SingleSpecEdit:
    def __init__(self, monkeypatch, out, pins, plan, blocks, live):
        self.out, self.pins, self.blocks, self.live = out, pins, blocks, live
        self.prompt_hash = sha256(plan["prompt"].encode()).hexdigest()
        self.anchor_hash = plan["reference_sha256"]
        self.marker = Path(os.environ["SONA_SPEC_ATTEMPT"])
        assert self.marker.parent.is_dir() and not self.marker.exists()
        raw_receipt = Path(os.environ["SONA_SPEC_QUOTE_RECEIPT"]).read_bytes()
        receipt = json.loads(raw_receipt)
        self.quote_hash = sha256(raw_receipt).hexdigest()
        assert receipt["verified"] and receipt["official_price"] and receipt["wallet_covers_quote"]
        assert receipt["disposition"] == "cancelled_native_quote" and receipt["wallet_delta_usd"] == 0
        assert receipt["supplier_uploads"] == receipt["supplier_submits"] == 0 and not receipt["browser_job_posts"]
        assert receipt["pins"] == pins and receipt["brief"] == plan["brief"]
        assert receipt["reference"]["sha256"] == self.anchor_hash
        [role] = receipt["planned_rows"]
        assert role["role"] == plan["role"] and role["prompt_sha256"] == self.prompt_hash
        [price] = receipt["prices"]
        assert price["model"] == receipt["model"] == MODEL and price["parameters"] == TIER
        self.amount = Decimal(price["amount_usd"])
        assert self.amount == Decimal(str(receipt["confirmed_quote_usd"])) == Decimal("0.1035")
        self.origin = ORIGIN if live else wavespeed._base()
        self.key = credential() if live else None
        self.delegate = aiohttp.ClientSession._request
        self.forward = RAW_REQUEST if live else self.delegate
        self.prices, self.audit = [], []
        self.ask = self.source_url = self.result_url = self.task = self.original = None
        self.released = self.uploaded = self.submitted = False
        original_download = wavespeed._download

        async def request(session, method, url, *args, **kwargs):
            return await self.request(session, method, url, *args, **kwargs)

        async def download(_session, task, index, url):
            assert task == self.task and index == 0 and str(url) == self.result_url
            async with aiohttp.ClientSession() as clean:
                return await original_download(clean, task, index, url)

        monkeypatch.setattr(aiohttp.ClientSession, "_request", request)
        monkeypatch.setattr(wavespeed, "_download", download)

    def record(self, event, **fields):
        row = {"event": event, **fields}
        self.audit.append(row)
        with (self.out / "supplier-ledger.jsonl").open("a") as file:
            file.write(json.dumps(row) + "\n")

    def counts(self):
        return [len(self.prices), int(self.submitted), int(self.uploaded)]

    def started(self):
        return self.released and any(row.get("ask_id") == self.ask and row.get("status") == "answered"
                                     and row.get("selected") == ["start"] for row in self.blocks())

    async def stage(self, quote, opening_balance):
        assert self.counts() == [1, 0, 0] and opening_balance >= self.amount
        assert quote["price_state"] == "quote" and len(quote["lines"]) == 1
        assert self.ask is None and quote["ask_id"]
        self.ask = quote["ask_id"]
        challenge = {"pins": self.pins, "ask": self.ask, "supplier_usd": str(self.amount),
                     "model": MODEL, "tier": TIER, "reference_sha256": self.anchor_hash,
                     "prompt_sha256": self.prompt_hash, "official_quote_sha256": self.quote_hash}
        (self.out / "review-ready.json").write_text(json.dumps(challenge, indent=2) + "\n")
        self.record("native_quote", **challenge)
        if self.live:
            release = self.out / "release.json"
            deadline = asyncio.get_running_loop().time() + 220
            while not release.is_file():
                assert asyncio.get_running_loop().time() < deadline, "No explicit release of the live quote"
                await asyncio.sleep(0.2)
            assert json.loads(release.read_bytes()) == challenge
        self.released = True

    async def request(self, session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        path, verb = address.path, method.upper()
        kwargs["allow_redirects"] = False
        if self.live:
            kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
        if str(url) == self.result_url:
            assert verb == "GET" and self.task and self.original is None
            assert not any(key.lower() == "authorization" for key in session.headers)
            response = await self.forward(session, method, url, *args, **kwargs)
            response.raise_for_status()
            raw = await response.read()
            with Image.open(BytesIO(raw)) as media:
                ext = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[media.format]
                pixels = list(media.size)
            name = f"supplier-specifications.{ext}"
            with (self.out / name).open("xb") as file:
                file.write(raw)
            self.original = {"file": name, "pixels": pixels, "sha256": sha256(raw).hexdigest(), "bytes": len(raw)}
            self.record("original", **self.original)
            return response
        if f"{address.scheme}://{address.netloc}" != self.origin:
            kwargs.pop("proxy", None)
            return await self.delegate(session, method, url, *args, **kwargs)
        assert not (address.query or address.fragment or address.username)
        if self.live:
            kwargs["headers"] = {**(kwargs.get("headers") or {}), "Authorization": "Bearer " + self.key}
        if verb == "GET" and path in {MODELS, BALANCE}:
            response = await self.forward(session, method, url, *args, **kwargs)
            self.record("read", path=path, status=response.status)
            return response
        if verb == "POST" and path in {PRICE, "/api/v3/" + MODEL}:
            data = kwargs.get("json") or json.loads(kwargs["data"])
        if verb == "POST" and path == PRICE:
            assert data == {"model_id": MODEL, "input": TIER} and len(self.prices) < 2
            assert not self.prices or self.started()
            response = await self.forward(session, method, url, *args, **kwargs)
            response.raise_for_status()
            amount = Decimal(str(wavespeed._official_price_amount(await response.json(content_type=None))))
            assert amount == self.amount
            self.prices.append(amount)
            self.record("price", usd=str(amount), model=MODEL, input=TIER)
            return response
        assert self.started(), "Supplier media is disabled before the native Start"
        if verb == "POST" and path == "/api/v3/media/upload/binary":
            assert self.counts() == [2, 0, 0]
            [(properties, _, raw)] = kwargs["data"]._fields
            assert properties["name"] == "file" and isinstance(raw, bytes) and sha256(raw).hexdigest() == self.anchor_hash
            self.uploaded = True
            self.record("upload_attempt", sha256=self.anchor_hash, bytes=len(raw))
            response = await self.forward(session, method, url, *args, **kwargs)
            response.raise_for_status()
            self.source_url = (await response.json(content_type=None))["data"]["download_url"]
            self.check_result_url(self.source_url)
            self.record("upload_accepted", sha256=self.anchor_hash, http=response.status)
            return response
        if verb == "POST" and path == "/api/v3/" + MODEL:
            assert self.counts() == [2, 0, 1] and self.source_url
            assert {key: value for key, value in data.items() if key != "prompt"} == {**TIER, "images": [self.source_url]}
            assert sha256(data["prompt"].encode()).hexdigest() == self.prompt_hash
            with self.marker.open("x") as file:
                json.dump({"ask": self.ask, "reference_sha256": self.anchor_hash, "prompt_sha256": self.prompt_hash}, file)
                file.flush()
                os.fsync(file.fileno())
            self.submitted = True
            self.record("generation_attempt", ask=self.ask, prompt_sha256=self.prompt_hash)
            response = await self.forward(session, method, url, *args, **kwargs)
            response.raise_for_status()
            self.task = (await response.json(content_type=None))["data"]["id"]
            assert TASK_ID.fullmatch(self.task)
            self.record("generation_accepted", task=self.task, http=response.status)
            return response
        if verb == "GET" and self.task and path == f"/api/v3/predictions/{self.task}/result":
            response = await self.forward(session, method, url, *args, **kwargs)
            if response.ok:
                result = (await response.json(content_type=None))["data"]
                assert result["id"] == self.task
                if result["status"] == "completed":
                    [output] = result["outputs"]
                    self.check_result_url(output)
                    assert self.result_url in (None, output)
                    self.result_url = output
            return response
        raise AssertionError("Unexpected WaveSpeed action for the one-slot SONA spec edit")

    def check_result_url(self, url):
        address = urlsplit(url)
        assert address.hostname and not address.username and not address.fragment
        if self.live:
            assert address.scheme == "https" and address.port in (None, 443)
        else:
            assert f"{address.scheme}://{address.netloc}" == self.origin
