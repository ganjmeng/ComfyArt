"""Bind a single paid Sunburst edit to the verified studio source and native quote."""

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
from official_quote import EXPECTED, MODEL, ORIGIN, RAW_REQUEST, get_credential

SOURCE_SHA = "fc5b929f447fd698f7496913d63a37ce614589888d50186fd3d410bfcc181165"
TASK = re.compile(r"[A-Za-z0-9_-]+\Z")


class StudioEdit:
    def __init__(self, monkeypatch, out, pin, brief, photo, blocks):
        self.out, self.pin, self.blocks = out, pin, blocks
        self.key, self.delegate = get_credential(), aiohttp.ClientSession._request
        self.prompt_sha = sha256(photo.strip().encode()).hexdigest()
        self.attempt = Path(os.environ["STUDIO_ONE_PAID_ATTEMPT"])
        assert not self.attempt.exists()
        paid_quote = Path(os.environ["STUDIO_OFFICIAL_RECEIPT"]).read_bytes()
        official = json.loads(paid_quote)
        dry = json.loads(Path(os.environ["STUDIO_DRY_RECEIPT"]).read_bytes())
        assert dry["candidate"] == official["candidate"] == pin and dry["brief"] == official["brief"] == brief
        assert dry["reference_sha256"] == official["reference_sha256"] == SOURCE_SHA
        assert dry["observed"] and dry["wire_counts"] == [2, 1, 1] and len(dry["start"]) == 1
        [[model, submit]] = dry["provider"]["submits"]
        assert model == MODEL and sha256(submit["prompt"].strip().encode()).hexdigest() == self.prompt_sha
        assert official["observed"] and official["mode"] == "cancel" and official["wire_counts"] == [1, 0, 0]
        assert official["wallet_delta_usd"] == 0 and official["wallet_covers_quote"] and not official["official_rejected_operations"]
        assert dry["model_answer_receipts"] == official["model_answer_receipts"]
        self.amount = Decimal(str(official["official_price_usd"]))
        assert 0 < self.amount <= Decimal(os.environ["STUDIO_QUOTE_USD"])
        self.quote_sha = sha256(paid_quote).hexdigest()
        self.original_download = wavespeed._download
        self.prices, self.audit = [], []
        self.ask = self.source = self.result_url = self.task = self.original = None
        self.released = self.uploaded = self.submitted = False
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)

        async def request(session, method, url, *args, **kwargs):
            return await self.request(session, method, url, *args, **kwargs)

        monkeypatch.setattr(aiohttp.ClientSession, "_request", request)
        monkeypatch.setattr(wavespeed, "_download", self.download)

    def record(self, event, **fields):
        row = {"event": event, **fields}
        self.audit.append(row)
        with (self.out / "supplier-ledger.jsonl").open("a") as file:
            file.write(json.dumps(row) + "\n")

    def counts(self):
        return [len(self.prices), int(self.submitted), int(self.uploaded)]

    def start_seen(self):
        return self.released and any(
            row.get("ask_id") == self.ask and row.get("status") == "answered"
            and row.get("selected") == ["start"] for row in self.blocks()
        )

    async def stage(self, quote, line, balance):
        assert self.counts() == [1, 0, 0] and balance >= self.amount
        assert line.source == "quote" and Decimal(str(line.amount)) == self.amount
        self.ask = quote["ask_id"]
        challenge = {"candidate": self.pin, "ask": self.ask, "supplier_usd": str(self.amount),
                     "model": MODEL, "quote_input": EXPECTED["input"], "source_sha256": SOURCE_SHA,
                     "prompt_sha256": self.prompt_sha, "official_receipt_sha256": self.quote_sha}
        with (self.out / "review-ready.json").open("x") as file:
            json.dump(challenge, file)
        self.record("quote", **challenge)
        release = self.out / "release.json"
        deadline = asyncio.get_running_loop().time() + 220
        while not release.is_file():
            assert asyncio.get_running_loop().time() < deadline, "Native card was not released"
            await asyncio.sleep(0.2)
        assert json.loads(release.read_bytes()) == challenge
        self.released = True

    async def balance(self):
        async with aiohttp.ClientSession() as session:
            async with session.get(ORIGIN + "/api/v3/balance") as response:
                response.raise_for_status()
                return Decimal(str((await response.json())["data"]["balance"]))

    async def download(self, session, task, index, url):
        assert task == self.task and index == 0 and str(url) == self.result_url
        async with aiohttp.ClientSession() as clean:
            return await self.original_download(clean, task, index, url)

    async def request(self, session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        path, verb = address.path, method.upper()
        if str(url) == self.result_url:
            assert self.task and verb == "GET" and self.original is None
            assert not any(name.lower() == "authorization" for name in session.headers)
            kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
            kwargs["allow_redirects"] = False
            response = await RAW_REQUEST(session, method, url, *args, **kwargs)
            response.raise_for_status()
            raw = await response.read()
            with Image.open(BytesIO(raw)) as media:
                ext = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[media.format]
                pixels = list(media.size)
            filename = f"supplier-original.{ext}"
            with (self.out / filename).open("xb") as file:
                file.write(raw)
            self.original = {"file": filename, "pixels": pixels, "sha256": sha256(raw).hexdigest(), "bytes": len(raw)}
            self.record("original", task=self.task, **self.original)
            return response
        if address.hostname != "api.wavespeed.ai":
            return await self.delegate(session, method, url, *args, **kwargs)
        assert address.scheme == "https" and address.netloc == "api.wavespeed.ai" and not address.query and not address.fragment
        kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
        kwargs["allow_redirects"] = False
        kwargs["headers"] = {**(kwargs.get("headers") or {}), "Authorization": "Bearer " + self.key}
        data = kwargs.get("json")
        if verb == "GET" and path in {"/api/v3/models", "/api/v3/balance"}:
            response = await RAW_REQUEST(session, method, url, *args, **kwargs)
            self.record("read", path=path, status=response.status)
            return response
        if verb == "POST" and path == "/api/v3/model/price":
            if data is None:
                data = json.loads(kwargs["data"])
            assert data == EXPECTED and len(self.prices) < 2
            assert not self.prices or self.start_seen()
            response = await RAW_REQUEST(session, method, url, *args, **kwargs)
            response.raise_for_status()
            amount = Decimal(str(wavespeed._official_price_amount(await response.json(content_type=None))))
            assert amount == self.amount
            self.prices.append(amount)
            self.record("price", usd=str(amount), model=MODEL, input=EXPECTED["input"])
            return response
        assert self.start_seen()
        if verb == "POST" and path == "/api/v3/media/upload/binary":
            assert self.counts() == [2, 0, 0]
            [(properties, headers, raw)] = kwargs["data"]._fields
            assert properties["name"] == "file" and isinstance(raw, bytes) and sha256(raw).hexdigest() == SOURCE_SHA
            self.uploaded = True
            self.record("upload_attempt", sha256=SOURCE_SHA, bytes=len(raw))
            response = await RAW_REQUEST(session, method, url, *args, **kwargs)
            response.raise_for_status()
            self.source = (await response.json(content_type=None))["data"]["download_url"]
            address = urlsplit(self.source)
            assert address.scheme == "https" and address.hostname and not address.username
            self.record("upload_accepted", sha256=SOURCE_SHA, http=response.status)
            return response
        if verb == "POST" and path == "/api/v3/" + MODEL:
            assert self.counts() == [2, 0, 1] and self.source
            if data is None:
                data = json.loads(kwargs["data"])
            assert set(data) == {"images", "prompt", "aspect_ratio", "resolution"}
            assert data["aspect_ratio"] == "3:4" and data["resolution"] == "2k" and data["images"] == [self.source]
            assert sha256(data["prompt"].strip().encode()).hexdigest() == self.prompt_sha
            self.submitted = True
            with self.attempt.open("x") as file:
                json.dump({"ask": self.ask, "source_sha256": SOURCE_SHA, "prompt_sha256": self.prompt_sha}, file)
                file.flush()
                os.fsync(file.fileno())
            self.record("generation_attempt", ask=self.ask, prompt_sha256=self.prompt_sha)
            response = await RAW_REQUEST(session, method, url, *args, **kwargs)
            response.raise_for_status()
            self.task = (await response.json(content_type=None))["data"]["id"]
            assert TASK.fullmatch(self.task)
            self.record("generation_accepted", task=self.task, http=response.status)
            return response
        if verb == "GET" and self.task and path == f"/api/v3/predictions/{self.task}/result":
            response = await RAW_REQUEST(session, method, url, *args, **kwargs)
            if response.ok:
                data = (await response.json(content_type=None))["data"]
                assert data["id"] == self.task
                if data["status"] == "completed":
                    [output] = data["outputs"]
                    delivery = urlsplit(output)
                    assert delivery.scheme == "https" and delivery.hostname and not delivery.username
                    assert self.result_url in (None, output)
                    self.result_url = output
            return response
        raise AssertionError("Unexpected provider action in the paid studio case")
