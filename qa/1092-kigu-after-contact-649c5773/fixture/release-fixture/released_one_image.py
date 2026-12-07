"""One reference-free image transport with a verified quote and exact native release."""

import asyncio
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from time import time
from urllib.parse import urlsplit
from uuid import uuid4

import aiohttp
from PIL import Image

from ComfyArt.api import chat_store, wavespeed
from one_image_fence import OneImageFence, read_official_quote
from quote_transport import BALANCE, MODELS, ORIGIN, PRICE, RAW_REQUEST, credential


def verified_quote(path, scenario, *, live):
    raw = path.read_bytes()
    if live:
        assert sha256(raw).hexdigest() == "7b852ee50bbafb245ee6486edade6656966b0c7649d90d07770cda0d003c763b"
        return read_official_quote(path, scenario)
    receipt = json.loads(raw)
    assert receipt["verified"] and receipt["supplier_mode"] == "dry" and receipt["official_price"] is False
    assert all(receipt[key] == scenario[key] for key in
               ("pins", "stage", "role", "brief_sha256", "prompt_sha256", "intake_answers"))
    assert all(receipt[key] == 0 for key in
               ("confirmed_job_posts", "supplier_uploads", "supplier_submits", "uploaded_refs", "canvas_images", "stage_two_quotes"))
    [price] = receipt["prices"]
    assert price["model"] == scenario["model"] and price["parameters"] == scenario["tier"]
    assert price["http"] == 200 and receipt["cancel"]["http"] == 202 and receipt["wallet_delta_usd"] == "0"
    return {"sha256": sha256(raw).hexdigest(), "amount_usd": price["amount_usd"],
            "native_total_label": receipt["native_quote"]["total"], "expires_at": None}


class ReleasedOneImage(OneImageFence):
    def __init__(self, monkeypatch, out, scenario, quote, mirror, *, live, marker, maximum, proxy=None):
        super().__init__(monkeypatch, out, scenario, quote, marker_path=marker)
        self.live, self.out, self.mirror = live, out, mirror
        self.amount = Decimal(quote["amount_usd"])
        assert 0 < self.amount <= maximum and maximum.is_finite()
        self.key = credential() if live else None
        self.proxy = proxy if live else None
        self.destination = ORIGIN if live else wavespeed._base()
        self.upstream = RAW_REQUEST if live else self.forward
        self.price_count = 0
        self.release = self.opening = None
        if live:
            monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)
        original_download = wavespeed._download

        async def without_auth(_session, task, index, url):
            assert task == self.task and index == 0 and str(url) == self.output_url
            async with aiohttp.ClientSession() as clean:
                return await original_download(clean, task, index, url)

        monkeypatch.setattr(wavespeed, "_download", without_auth)

    def record(self, event, **fields):
        row = {"event": event, **fields}
        self.audit.append(row)
        with (self.out / "supplier-ledger.jsonl").open("a") as ledger:
            ledger.write(json.dumps(row, ensure_ascii=False) + "\n")

    def request_options(self):
        if not self.live:
            return {"allow_redirects": False}
        return {"allow_redirects": False, "proxy": self.proxy, "headers": {"Authorization": f"Bearer {self.key}"}}

    async def balance(self):
        async with aiohttp.ClientSession() as session:
            async with session.get(self.destination + BALANCE) as response:
                assert response.status == 200
                amount = Decimal(str((await response.json())["data"]["balance"]))
                assert amount.is_finite() and amount >= 0
                return amount

    async def await_release(self, pending):
        [native] = [block for message in chat_store.list_messages(self.quote_chat) for block in message.get("blocks", [])
                    if block.get("kind") == "plan_quote" and block.get("status") == "pending"]
        assert pending["ask_id"] == native["ask_id"] and self.price_count == 1 and self.opening >= self.amount
        assert native["total"] == self.historical_quote["native_total_label"] and not self.marker.exists()
        # The prior cancelled card pins the price; the fresh native card controls release expiry.
        expires = min(time() + 210, native["expires_at"])
        assert time() < expires
        challenge = {"pins": self.scenario["pins"], "scenario": self.scenario["scenario"], "mode": "live" if self.live else "simulate",
                     "nonce": uuid4().hex, "ask_id": native["ask_id"], "role": self.scenario["role"], "stage": self.scenario["stage"],
                     "model": self.scenario["model"], "tier": self.scenario["tier"], "source_count": 0,
                     "prompt_sha256": self.scenario["prompt_sha256"], "official_quote_sha256": self.historical_quote["sha256"],
                     "supplier_usd": str(self.amount), "expires_at": expires}
        challenge_path = self.out / "review-ready.json"
        with challenge_path.open("x") as output:
            output.write(json.dumps(challenge, ensure_ascii=False, indent=2) + "\n")
        if self.live:
            release = self.out / "release.json"
            while not release.is_file():
                assert time() < expires, "Native challenge expired before release"
                await asyncio.sleep(0.2)
            assert not release.is_symlink() and json.loads(release.read_bytes()) == challenge
        self.release = challenge
        self.check_release(native["ask_id"])
        self.record("released" if self.live else "simulated_release", ask_id=native["ask_id"],
                    source_count=0, quote_sha256=self.historical_quote["sha256"])

    def check_release(self, ask_id):
        assert self.release and self.release["ask_id"] == ask_id and time() < self.release["expires_at"]

    async def record_price(self, response):
        assert response.status == 200
        numeric = Decimal(str(wavespeed._official_price_amount(await response.json())))
        assert numeric == self.amount
        self.price_count += 1
        self.record("initial_native_price" if self.price_count == 1 else "post_start_price_recheck",
                    model=self.scenario["model"], tier=self.scenario["tier"], amount_usd=str(numeric), http=response.status)

    async def request(self, session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        assert not (address.username or address.password or address.fragment)
        kwargs["allow_redirects"] = False
        origin = f"{address.scheme}://{address.netloc}"
        verb, path = method.upper(), address.path
        if origin != self.destination and address.scheme == "http" and address.hostname == "127.0.0.1":
            kwargs.pop("proxy", None)
            return await self.forward(session, method, url, *args, **kwargs)

        if self.output_url and str(url) == self.output_url:
            assert verb == "GET" and self.task and not self.original
            assert not any(key.lower() == "authorization" for key in session.headers)
            assert not any(key.lower() == "authorization" for key in (kwargs.get("headers") or {}))
            if self.live:
                kwargs["proxy"] = self.proxy
            try:
                response = await self.upstream(session, method, url, *args, **kwargs)
                assert response.status == 200
                raw = await response.read()
            except aiohttp.ClientError:
                raise RuntimeError("Supplier result download failed") from None
            with Image.open(BytesIO(raw)) as image:
                media_format = image.format
                extension, content_type = {"PNG": ("png", "image/png"), "JPEG": ("jpg", "image/jpeg")}[media_format]
                assert response.content_type in {content_type, "application/octet-stream"}
                pixels = list(image.size)
                image.verify()
            filename = f"supplier-original.{extension}"
            with (self.out / filename).open("xb") as output:
                output.write(raw)
            self.original = {"pixels": pixels, "sha256": sha256(raw).hexdigest(), "bytes": len(raw),
                             "filename": filename, "format": media_format, "content_type": content_type,
                             "upstream_content_type": response.content_type}
            self.record("supplier_original", **self.original)
            return response

        assert origin == self.destination and not address.query
        kwargs.update(self.request_options())
        model = self.scenario["model"]
        pricing = {"model_id": model, "input": self.scenario["tier"]}
        if verb == "GET" and path in {BALANCE, MODELS}:
            return await self.upstream(session, method, url, *args, **kwargs)
        if verb == "POST" and path == PRICE:
            assert self.price_count == 0 and not self.confirmation and not self.marker.exists()
            assert kwargs.get("json") == pricing
            response = await self.upstream(session, method, url, *args, **kwargs)
            await self.record_price(response)
            self.priced = True
            if self.live:
                self.mirror["quotes"].append(pricing)
            return response
        if verb == "POST" and path == "/api/v3/" + model:
            assert self.confirmation and self.price_count == 1 and not self.marker.exists()
            self.check_release(self.confirmation)
            body = kwargs.get("json") or json.loads(kwargs["data"])
            assert {key: value for key, value in body.items() if key != "prompt"} == self.scenario["tier"]
            prompt = body["prompt"]
            assert sha256(prompt.encode()).hexdigest() == self.scenario["prompt_sha256"]
            assert not re.search(r"(?:https?://|data:image|\b[0-9a-f]{64}\b)", prompt, re.IGNORECASE)
            self.reserve()
            response = await self.upstream(session, "POST", self.destination + PRICE, json=pricing, **self.request_options())
            async with response:
                await self.record_price(response)
            self.check_release(self.confirmation)
            self.record("generation_attempt", ask_id=self.confirmation, source_count=0, raw_url_input_count=0,
                        literal_hash_input_count=0, prompt_sha256=self.scenario["prompt_sha256"])
            response = await self.upstream(session, method, url, *args, **kwargs)
            assert response.status == 200
            self.task = (await response.json())["data"]["id"]
            assert re.fullmatch(r"[A-Za-z0-9_-]{1,128}", self.task)
            if self.live:
                self.mirror["submits"].append((model, body))
            self.record("generation_accepted", task=self.task)
            return response
        if verb == "GET" and self.task and path == f"/api/v3/predictions/{self.task}/result":
            response = await self.upstream(session, method, url, *args, **kwargs)
            assert response.status == 200
            job = (await response.json())["data"]
            assert job["id"] == self.task
            if job["status"] == "completed":
                [output] = job["outputs"]
                target = urlsplit(output)
                assert target.hostname and not (target.username or target.password or target.fragment)
                if self.live:
                    assert target.scheme == "https" and target.port in {443, None}
                else:
                    assert f"{target.scheme}://{target.netloc}" == self.destination and not target.query
                assert self.output_url in {None, output}
                self.output_url = output
            return response
        raise AssertionError(f"Unexpected supplier operation {verb} {path}")
