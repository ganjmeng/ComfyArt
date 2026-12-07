"""Exact Qwen square transport boundary for the frozen KIGU replay."""
from decimal import Decimal
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import shlex
from urllib.parse import urlsplit

import aiohttp
from PIL import Image

from ComfyArt.api import wavespeed

RAW_REQUEST = aiohttp.ClientSession._request
MODELS = "/api/v3/models"
BALANCE = "/api/v3/balance"
PRICE = "/api/v3/model/price"
UPLOAD = "/api/v3/media/upload/binary"
POLL = re.compile(r"/api/v3/predictions/([A-Za-z0-9_-]+)/result\Z")
TASK = re.compile(r"[A-Za-z0-9_-]+\Z")
MODEL = "wavespeed-ai/qwen-image-2.0/edit"
SIZE = "2048*2048"
PIXELS = (2048, 2048)


def exact_quote(body):
    assert body == {"model_id": MODEL, "input": {"size": SIZE, "images": ["ref-1"]}}, (
        "Expected Qwen exact-square price with one non-media placeholder"
    )


def exact_submit(body, source_url, prompt_sha256):
    assert set(body) == {"size", "images", "prompt"}, "Unexpected Qwen provider submit fields"
    assert body["size"] == SIZE and body["images"] == [source_url]
    assert isinstance(body["prompt"], str) and sha256(body["prompt"].encode()).hexdigest() == prompt_sha256



def live_credential():
    path = Path(os.environ["KUROBREW_PHASE2_AUTH_FILE"])
    stat = path.stat()
    assert stat.st_uid == os.getuid() and stat.st_mode & 0o077 == 0
    for line in path.read_text().splitlines():
        name, separator, value = line.strip().removeprefix("export ").partition("=")
        if separator and name.strip() == "WAVESPEED_API_KEY":
            [key] = shlex.split(value, comments=True)
            assert key
            return key
    raise ValueError("Protected provider file has no WaveSpeed assignment")


def json_body(kwargs):
    body = kwargs.get("json")
    if body is None:
        body = json.loads(kwargs["data"])
    assert isinstance(body, dict)
    return body


def usd(value):
    amount = Decimal(str(value))
    assert amount.is_finite() and amount >= 0
    return amount


class SupplierFence:
    allow_live = False

    def __init__(self, out, origin, model, ratios, source_sha, key, blocks, *, price_only=False, skill='premium-website'):
        self.out, self.origin, self.model, self.ratios = out, urlsplit(origin).netloc, model, ratios
        self.scheme = urlsplit(origin).scheme
        self.source_sha, self.key, self.blocks = source_sha, key, blocks
        self.skill = skill
        assert model == MODEL and ratios == ("1:1",)
        assert not key or price_only or self.allow_live, "Official execution requires the dedicated live fence"
        assert (self.scheme, self.origin) == ("https", "api.wavespeed.ai") if key else self.scheme == "http"
        self.price_only = price_only
        self.cap = None if price_only else Decimal("0.414")
        self.attempt_dir = out
        self.chat, self.ask, self.total = "", "", 0.0
        self.rows, self.prices, self.tasks, self.originals, self.downloads = {}, {}, {}, {}, {}
        self.attempts, self.uploads = [], {}
        self.catalog_reads = []
        self.released, self.upload_attempted = False, False

    def record(self, kind, **fields):
        with (self.out / "supplier-ledger.jsonl").open("a") as log:
            log.write(json.dumps({"kind": kind, **fields}, ensure_ascii=False) + "\n")

    def stage(self, ask, steps, lines, source_shape):
        assert ask and not self.ask
        for ratio, step, line in zip(self.ratios, steps, lines, strict=True):
            args = step["arguments"]
            assert step["tool"] == "generate_image" and args["skill"] == self.skill
            assert args["count"] == 1 and args["ratio"] == ratio
            assert (args["width"], args["height"]) == PIXELS
            assert args["refs"] == [source_shape] and args["ref_modes"] == ["content"]
            amount = usd(line.amount)
            assert self.prices[ratio] == amount
            self.rows[ratio] = {"prompt_sha256": sha256(args["prompt"].encode()).hexdigest(),
                                "usd": str(amount), "role": step["text"], "size": SIZE}
        assert len({r["prompt_sha256"] for r in self.rows.values()}) == len(self.ratios)
        total = sum(usd(r["usd"]) for r in self.rows.values())
        assert 0 < total and (self.cap is None or total <= self.cap), "Official total exceeds the explicit media cap"
        self.ask, self.total = ask, float(total)
        self.record("quote", ask=ask, exact_total_usd=str(total), rows=self.rows, source_sha256=self.source_sha)
        with (self.out / "review-ready.json").open("x") as file:
            json.dump(self.challenge(), file)

    def challenge(self):
        return {"ask": self.ask, "model": self.model, "source_sha256": self.source_sha,
                "rows": self.rows, "total_usd": self.total, "size": SIZE}

    async def release(self, balance):
        assert not self.price_only and usd(balance) >= usd(self.total)
        self.released = True

    def check_start(self):
        assert not self.price_only and self.released and any(
            block.get("ask_id") == self.ask and block.get("kind") == "plan_quote"
            and block.get("status") == "answered" and block.get("selected") == ["start"]
            for block in self.blocks()
        ), "Supplier media requires this exact native Start"

    def install(self, monkeypatch):
        fallback = aiohttp.ClientSession._request
        forward = RAW_REQUEST if self.key else fallback
        original_download = wavespeed._download

        async def download(_session, task, index, url):
            assert index == 0 and self.downloads.get(str(url)) == task
            async with aiohttp.ClientSession() as session:
                return await original_download(session, task, index, url)

        async def request(session, method, url, *args, **kwargs):
            address = urlsplit(str(url))
            verb, path = method.upper(), address.path
            kwargs["allow_redirects"] = False
            if str(url) in self.downloads:
                assert verb == "GET" and "Authorization" not in session.headers
                task = self.downloads[str(url)]
                if self.key:
                    kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
                response = await forward(session, method, url, *args, **kwargs)
                assert response.ok
                raw = await response.read()
                ratio = next(ratio for ratio, accepted in self.tasks.items() if task == accepted)
                assert task not in self.originals
                with Image.open(io.BytesIO(raw)) as image:
                    extension = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[image.format]
                    pixels = list(image.size)
                original = self.out / f"supplier-original.{extension}"
                with original.open("xb") as file:
                    file.write(raw)
                self.originals[task] = {"ratio": ratio, "sha256": sha256(raw).hexdigest(), "bytes": len(raw),
                                        "supplier_file": original.name, "supplier_pixels": pixels}
                self.record("original", task=task, **self.originals[task])
                return response
            if (address.scheme, address.netloc) != (self.scheme, self.origin) or not path.startswith("/api/v3/"):
                return await fallback(session, method, url, *args, **kwargs)
            assert not address.query and not address.fragment and not address.username
            if self.key:
                kwargs["headers"] = {**(kwargs.get("headers") or {}), "Authorization": "Bearer " + self.key}
                kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
            if verb == "GET" and path in (MODELS, BALANCE):
                assert kwargs.get("data") is None and kwargs.get("json") is None
                response = await forward(session, method, url, *args, **kwargs)
                event = "catalog_get" if path == MODELS else "balance_get"
                self.record(event, http=response.status)
                if path == MODELS:
                    self.catalog_reads.append(response.status)
                return response
            if verb == "POST" and path == PRICE:
                body = json_body(kwargs)
                exact_quote(body)
                ratio = self.ratios[0]
                response = await forward(session, method, url, *args, **kwargs)
                assert response.ok
                amount = wavespeed._official_price_amount(await response.json(content_type=None))
                self.prices[ratio] = usd(amount)
                self.record("price", model=self.model, size=SIZE, ratio=ratio, source_count=1, amount_usd=str(amount), http=response.status)
                return response

            self.check_start()
            if verb == "POST" and path == UPLOAD:
                assert not self.upload_attempted
                fields = getattr(kwargs.get("data"), "_fields", None)
                assert isinstance(fields, list) and len(fields) == 1
                props, _, raw = fields[0]
                assert props.get("name") == "file" and isinstance(raw, bytes)
                assert sha256(raw).hexdigest() == self.source_sha
                self.upload_attempted = True
                self.record("upload_attempt", sha256=self.source_sha, bytes=len(raw))
                response = await forward(session, method, url, *args, **kwargs)
                assert response.ok
                uploaded = (await response.json(content_type=None))["data"]["download_url"]
                delivery = urlsplit(uploaded)
                assert delivery.hostname and not delivery.username and (not self.key or delivery.scheme == "https")
                self.uploads[uploaded] = self.source_sha
                self.record("upload_accepted", http=response.status, sha256=self.source_sha)
                return response
            if verb == "POST" and path == "/api/v3/" + self.model:
                body = json_body(kwargs)
                ratio = self.ratios[0]
                row = self.rows.get(ratio)
                assert row and not self.attempts and self.prices[ratio] == usd(row["usd"])
                [source_url] = self.uploads
                exact_submit(body, source_url, row["prompt_sha256"])
                self.attempts.append(ratio)
                with (self.attempt_dir / ("attempt-" + ratio.replace(":", "-") + ".json")).open("x") as marker:
                    json.dump({"model": self.model, "ratio": ratio, "source_sha256": self.source_sha, **row}, marker)
                self.record("generation_attempt", model=self.model, ratio=ratio, **row)
                response = await forward(session, method, url, *args, **kwargs)
                assert response.ok
                task = (await response.json(content_type=None))["data"]["id"]
                assert isinstance(task, str) and TASK.fullmatch(task) and task not in self.tasks.values()
                self.tasks[ratio] = task
                self.record("generation_accepted", ratio=ratio, task=task, http=response.status)
                return response
            if verb == "GET" and (match := POLL.fullmatch(path)):
                task = match[1]
                assert task in self.tasks.values()
                response = await forward(session, method, url, *args, **kwargs)
                if response.ok:
                    data = (await response.json(content_type=None))["data"]
                    assert data["id"] == task
                    if data["status"] == "completed":
                        [output] = data["outputs"]
                        address = urlsplit(output)
                        assert address.hostname and not address.username and (not self.key or address.scheme == "https")
                        assert self.downloads.setdefault(output, task) == task
                return response
            raise AssertionError("Unexpected supplier action")

        monkeypatch.setattr(aiohttp.ClientSession, "_request", request)
        monkeypatch.setattr(wavespeed, "_download", download)
