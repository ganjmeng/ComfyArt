"""One no-reference image request, using exact observable native consent."""
import asyncio
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shlex
from urllib.parse import urlsplit

import aiohttp
from PIL import Image

from ComfyArt.api import wavespeed

MODEL = "openai/gpt-image-2.6-sunburst/text-to-image"
ORIGIN = "https://api.wavespeed.ai"
TIER = {"aspect_ratio": "3:4", "resolution": "2k"}
PRICE = "/api/v3/model/price"
MODEL_LIST = "/api/v3/models"
BALANCE = "/api/v3/balance"
POLL = re.compile(r"/api/v3/predictions/([A-Za-z0-9_-]+)/result\Z")
TASK = re.compile(r"[A-Za-z0-9_-]+\Z")
RAW_REQUEST = aiohttp.ClientSession._request


def credential():
    path = Path(os.environ["AIMODEL_AUTH_FILE"])
    stat = path.stat()
    assert stat.st_uid == os.getuid() and stat.st_mode & 0o077 == 0
    for line in path.read_text().splitlines():
        name, separator, value = line.strip().removeprefix("export ").partition("=")
        if separator and name.strip() == "WAVESPEED_API_KEY":
            [key] = shlex.split(value, comments=True)
            assert key
            return key
    raise ValueError("Protected auth file has no WaveSpeed assignment")


def usd(value):
    amount = Decimal(str(value))
    assert amount.is_finite() and amount >= 0
    return amount


def body_of(kwargs):
    body = kwargs.get("json")
    if body is None:
        body = json.loads(kwargs["data"])
    assert isinstance(body, dict)
    return body


def quote_tier(body):
    assert set(body) == {"model_id", "input"} and body["model_id"] == MODEL
    tier = body["input"]
    assert tier in (TIER, {**TIER, "quality": "medium"}), "Expected only 3:4 and 2K pricing fields"
    return tier


class SupplierFence:
    def __init__(self, out, origin, mode, pins, blocks):
        self.out, self.mode, self.pins, self.blocks = out, mode, pins, blocks
        self.origin = urlsplit(origin)
        self.key = credential() if mode in ("quote", "live") else None
        if self.key:
            assert origin == ORIGIN
        else:
            assert self.origin.scheme == "http" and self.origin.hostname in ("127.0.0.1", "localhost")
        self.ask, self.prompt_sha256, self.task, self.download = None, None, None, None
        self.tier, self.price, self.original = None, None, None
        self.started, self.submits = False, 0
        self.cap, self.review_sha = None, None
        self.catalog_reads = []
        if self.mode == "live":
            assert os.environ["AIMODEL_LIVE_APPROVED"] == "yes"
            self.cap = usd(os.environ["AIMODEL_LIVE_MAX_USD"])
            self.attempt_dir = Path(os.environ["AIMODEL_ATTEMPT_DIR"])
            raw_review = Path(os.environ["AIMODEL_OFFICIAL_RECEIPT"]).read_bytes()
            review = json.loads(raw_review)
            dry = json.loads(Path(os.environ["AIMODEL_DRY_RECEIPT"]).read_bytes())
            for proof, mode in ((dry, "dry"), (review, "quote")):
                assert proof["candidate"] == pins and proof["mode"] == mode and proof["observed"] is True
                assert proof["provider_model"] == MODEL and proof["provider_tier"] == TIER
                assert proof["source_ref_count"] == 0 and proof["wallet_delta_usd"] == 0
            assert dry["supplier_submits"] == 1 and dry["start"]["body"]["selected"] == ["start"]
            assert review["supplier_submits"] == 0 and not review["supplier_task"]
            assert review["disposition"] == "cancelled_native_quote" and not review.get("start")
            assert dry["effective_prompt_sha256"] == review["effective_prompt_sha256"]
            self.review_sha = sha256(raw_review).hexdigest()
            self.review_price, self.review_prompt = usd(review["supplier_price_usd"]), review["effective_prompt_sha256"]

    def record(self, kind, **fields):
        with (self.out / "supplier-ledger.jsonl").open("a") as stream:
            stream.write(json.dumps({"kind": kind, **fields}, ensure_ascii=False) + "\n")

    def stage(self, ask, step, line):
        assert not self.ask and ask and self.tier and self.price
        args = step["arguments"]
        assert step["tool"] == "generate_image" and args["skill"] == "ai-model"
        assert args["count"] == 1 and args["ratio"] == TIER["aspect_ratio"] and not args.get("refs") and not args.get("base")
        assert line.source == "quote" and line.units == 1 and usd(line.amount) == self.price
        self.ask = ask
        self.prompt_sha256 = sha256(args["prompt"].strip().encode()).hexdigest()
        if self.mode == "live":
            assert self.price == self.review_price and self.price <= self.cap
            assert self.prompt_sha256 == self.review_prompt
        self.record("native_quote", **self.challenge())
        with (self.out / "review-ready.json").open("x") as file:
            json.dump(self.challenge(), file)

    def challenge(self):
        return {"ask": self.ask, "model": MODEL, "tier": self.tier, "usd": str(self.price),
                "prompt_sha256": self.prompt_sha256, "candidate": self.pins,
                "official_receipt_sha256": self.review_sha}

    async def release(self, balance):
        assert self.mode != "quote" and self.ask and usd(balance) >= self.price
        if self.mode == "live":
            path = self.out / "release.json"
            clock = asyncio.get_running_loop().time
            until = clock() + 240
            while not path.is_file():
                remaining = until - clock()
                assert remaining > 0, "Exact live review was not released"
                await asyncio.sleep(min(remaining, 0.2))
            assert json.loads(path.read_bytes()) == self.challenge()
        self.started = True

    def check_start(self):
        assert self.mode != "quote" and self.started and any(
            block.get("ask_id") == self.ask and block.get("kind") == "plan_quote"
            and block.get("status") == "answered" and block.get("selected") == ["start"]
            for block in self.blocks()
        ), "Supplier job needs the exact native Start"

    def install(self, monkeypatch):
        fallback = aiohttp.ClientSession._request
        forward = RAW_REQUEST if self.key else fallback
        original_download = wavespeed._download

        async def download(_session, task, index, url):
            assert task == self.task and index == 0 and str(url) == self.download
            async with aiohttp.ClientSession() as session:
                return await original_download(session, task, index, url)

        async def request(session, method, url, *args, **kwargs):
            address = urlsplit(str(url))
            path = address.path
            verb = method.upper()
            kwargs["allow_redirects"] = False
            if str(url) == self.download and self.download is not None:
                assert verb == "GET" and self.original is None
                assert not any(key.lower() == "authorization" for key in session.headers)
                if self.key:
                    kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
                response = await forward(session, method, url, *args, **kwargs)
                response.raise_for_status()
                raw = await response.read()
                with Image.open(BytesIO(raw)) as image:
                    pixels = list(image.size)
                    suffix = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[image.format]
                filename = f"supplier-original.{suffix}"
                with (self.out / filename).open("xb") as file:
                    file.write(raw)
                self.original = {"sha256": sha256(raw).hexdigest(), "pixels": pixels,
                                 "bytes": len(raw), "file": filename}
                self.record("original", task=self.task, **self.original)
                return response
            if (address.scheme, address.netloc) != (self.origin.scheme, self.origin.netloc):
                return await fallback(session, method, url, *args, **kwargs)
            if not path.startswith("/api/v3/") and not self.key:
                return await fallback(session, method, url, *args, **kwargs)
            assert not address.query and not address.fragment and not address.username
            if self.key:
                kwargs["headers"] = {**(kwargs.get("headers") or {}), "Authorization": "Bearer " + self.key}
                kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
            if verb == "GET" and path in (MODEL_LIST, BALANCE):
                assert kwargs.get("data") is None and kwargs.get("json") is None
                response = await forward(session, method, url, *args, **kwargs)
                self.record("catalog_get" if path == MODEL_LIST else "balance_get", http=response.status)
                if path == MODEL_LIST:
                    self.catalog_reads.append(response.status)
                return response
            if verb == "POST" and path == PRICE:
                tier = quote_tier(body_of(kwargs))
                response = await forward(session, method, url, *args, **kwargs)
                response.raise_for_status()
                amount = usd(wavespeed._official_price_amount(await response.json(content_type=None)))
                if self.ask:
                    assert amount == self.price and tier == self.tier
                self.price, self.tier = amount, tier
                self.record("price", model=MODEL, tier=tier, usd=str(amount), http=response.status)
                return response
            if verb == "POST" and path == "/api/v3/" + MODEL:
                self.check_start()
                assert self.submits == 0
                body = body_of(kwargs)
                assert set(body) == {*self.tier, "prompt"}
                assert {name: body[name] for name in self.tier} == self.tier
                assert sha256(body["prompt"].encode()).hexdigest() == self.prompt_sha256
                self.submits = 1
                if self.mode == "live":
                    with (self.attempt_dir / "one-sunburst-attempt.json").open("x") as mark:
                        json.dump(self.challenge(), mark)
                self.record("generation_attempt", **self.challenge())
                response = await forward(session, method, url, *args, **kwargs)
                response.raise_for_status()
                task = (await response.json(content_type=None))["data"]["id"]
                assert isinstance(task, str) and TASK.fullmatch(task)
                self.task = task
                self.record("generation_accepted", task=task, http=response.status)
                return response
            if verb == "GET" and (poll := POLL.fullmatch(path)):
                self.check_start()
                assert self.task == poll.group(1)
                response = await forward(session, method, url, *args, **kwargs)
                if response.ok:
                    result = (await response.json(content_type=None))["data"]
                    assert result["id"] == self.task
                    if result["status"] == "completed":
                        [url] = result["outputs"]
                        delivery = urlsplit(url)
                        assert delivery.hostname and not delivery.username
                        assert delivery.scheme == "https" if self.key else delivery.hostname in ("localhost", "127.0.0.1")
                        assert self.download is None or self.download == url
                        self.download = url
                return response
            raise AssertionError("Unexpected supplier operation; uploads and alternate models are disallowed")

        monkeypatch.setattr(aiohttp.ClientSession, "_request", request)
        monkeypatch.setattr(wavespeed, "_download", download)
