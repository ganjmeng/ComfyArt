"""One approved native inpaint crop, with an evidence-bound provider boundary."""
import asyncio
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit
from uuid import uuid4

import aiohttp
from PIL import Image

from ComfyArt.api import wavespeed
from quote_transport import BALANCE, MODELS, ORIGIN, PRICE, RAW_REQUEST, credential

UPLOAD = "/api/v3/media/upload/binary"
KEEP = ". Keep everything else in the image unchanged."


def crop_bytes(source, box):
    x, y, w, h = (box[key] for key in ("x", "y", "w", "h"))
    output = BytesIO()
    with Image.open(BytesIO(source)) as original:
        original.convert("RGB").crop((x, y, x + w, y + h)).save(output, "PNG")
    return output.getvalue()


def verify_quote(plan, plan_hash, pin, quote_path):
    raw = quote_path.read_bytes()
    quote = json.loads(raw)
    assert quote["verified"] and quote["supplier_mode"] == "official" and quote["pins"] == pin
    assert quote["plan_sha256"] == plan_hash and quote["input_sha256"] == plan["source_sha256"]
    assert quote["prompt_sha256"] == plan["prompt_sha256"] and quote["disposition"] == "native_inpaint_quote_cancelled"
    assert quote["local_mask"]["crop"] == plan["native_crop"] and quote["local_mask"]["region_ids"] == ["C"]
    assert quote["local_mask"]["sha256"] == plan["native_mask_sha256"]
    assert Decimal(quote["wallet_delta_usd"]) == 0 and quote["preflight_http"] == 409 and quote["price_attempts"] == 1
    assert quote["supplier_media_uploads"] == quote["supplier_billed_tasks"] == quote["confirmed_job_posts"] == 0
    [price] = quote["prices"]
    assert price["http"] == 200 and price["model"] == plan["edit_model"] and price["parameters"] == plan["price_input"]
    amount = Decimal(price["amount_usd"])
    assert amount.is_finite() and amount > 0 and amount == Decimal(quote["price_usd"])
    return quote, amount, sha256(raw).hexdigest()


class MaskedEditFence:
    def __init__(self, monkeypatch, out, plan, plan_hash, pins, source, quote_path, *, live, marker, cap):
        quote, amount, quote_sha = verify_quote(plan, plan_hash, pins, quote_path)
        assert cap.is_finite() and amount <= cap
        self.out, self.plan, self.plan_hash, self.pins = out, plan, plan_hash, pins
        self.quote_sha, self.amount, self.live, self.marker = quote_sha, amount, live, marker
        assert self.marker.parent.is_dir() and not self.marker.exists() and not self.marker.is_symlink()
        self.mask_hash = quote["local_mask"]["sha256"]
        self.crop = crop_bytes(source, plan["native_crop"])
        self.crop_hash = sha256(self.crop).hexdigest()
        self.prompt_sha = sha256((plan["prompt"] + KEEP).encode()).hexdigest()
        self.model, self.tier = plan["edit_model"], plan["price_input"]
        self.proxy = os.environ.get("HTTPS_PROXY") or None
        self.base = ORIGIN if live else wavespeed._base()
        self.key = credential() if live else None
        self.delegate = aiohttp.ClientSession._request
        self.forward = RAW_REQUEST if live else self.delegate
        self.preflight, self.release = None, None
        self.confirmed = False
        self.prices = []
        self.uploaded_url = self.task = self.output_url = self.original = None
        self.upload_count = self.submit_count = 0
        if live:
            monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)
        original_download = wavespeed._download

        async def request(session, method, url, *args, **kwargs):
            return await self.request(session, method, url, *args, **kwargs)

        async def download(_session, task, index, url):
            assert task == self.task and index == 0 and str(url) == self.output_url
            async with aiohttp.ClientSession() as clean:
                return await original_download(clean, task, index, url)

        monkeypatch.setattr(aiohttp.ClientSession, "_request", request)
        monkeypatch.setattr(wavespeed, "_download", download)

    def record(self, event, **fields):
        with (self.out / "supplier-ledger.jsonl").open("a") as file:
            file.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")

    async def wallet(self):
        async with aiohttp.ClientSession() as session:
            async with session.get(self.base + BALANCE) as result:
                result.raise_for_status()
                return Decimal(str((await result.json())["data"]["balance"]))

    def quote_body(self):
        return {"model_id": self.model, "input": self.tier}

    async def review(self, preflight, mask_hash, opening):
        assert self.preflight is None and not self.marker.exists()
        assert self.prices == [self.amount] and self.upload_count == self.submit_count == 0
        assert mask_hash == self.mask_hash and opening >= self.amount
        self.preflight = preflight
        challenge = {
            "pins": self.pins, "scope": "one_masked_c_visible_ink_label_repair", "nonce": uuid4().hex,
            "sku": self.model, "price_input": self.tier, "amount_usd": str(self.amount),
            "quote_sha256": self.quote_sha, "plan_sha256": self.plan_hash,
            "original_sha256": self.plan["source_sha256"], "approved_selection_sha256": self.plan["approved_selection_sha256"],
            "native_mask_sha256": self.mask_hash, "native_crop": self.plan["native_crop"],
            "upload_crop_sha256": self.crop_hash, "provider_prompt_sha256": self.prompt_sha,
            "expires_at_unix": int(time.time()) + 210,
        }
        target = self.out / "review-ready.json"
        with target.open("x") as file:
            json.dump(challenge, file, indent=2)
            file.write("\n")
        if self.live:
            release = self.out / "release.json"
            while not release.is_file():
                assert time.time() < challenge["expires_at_unix"], "Native price release expired"
                await asyncio.sleep(0.2)
            assert not release.is_symlink() and json.loads(release.read_text()) == challenge
        self.release = challenge
        self.current_release()
        self.record("release", nonce=challenge["nonce"], supplier_usd=str(self.amount))

    def current_release(self):
        assert self.release and time.time() < self.release["expires_at_unix"]

    def present_confirmation(self, inputs, token):
        self.current_release()
        assert not self.confirmed and inputs == {**self.preflight, "confirmed": True, **({"confirm_token": token} if token else {})}
        self.confirmed = True
        self.record("native_confirmed")

    def official_url(self, value):
        address = urlsplit(value)
        assert address.hostname and not address.username and not address.password and not address.fragment
        if self.live:
            assert address.scheme == "https" and address.port in (None, 443) and "." in address.hostname
        else:
            assert f"{address.scheme}://{address.netloc}" == self.base

    async def record_price(self, response, event):
        response.raise_for_status()
        live_price = wavespeed._official_price_amount(await response.json(content_type=None))
        assert live_price is not None and Decimal(str(live_price)) == self.amount
        self.prices.append(self.amount)
        self.record(event, amount_usd=str(self.amount), model=self.model, tier=self.tier, http=response.status)

    async def before_crop_upload(self):
        self.current_release()
        assert self.confirmed and self.prices == [self.amount] and self.upload_count == self.submit_count == 0
        with self.marker.open("x") as file:
            json.dump(self.release, file, indent=2)
            file.flush()
            os.fsync(file.fileno())
        headers = {"Authorization": "Bearer " + self.key} if self.live else {}
        async with aiohttp.ClientSession() as price_session:
            response = await self.forward(price_session, "POST", self.base + PRICE, json=self.quote_body(),
                                          headers=headers, proxy=self.proxy if self.live else None,
                                          allow_redirects=False, timeout=aiohttp.ClientTimeout(total=25))
            async with response:
                await self.record_price(response, "post_confirm_price_recheck")
        self.current_release()

    async def request(self, session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        verb, path = method.upper(), address.path
        origin = f"{address.scheme}://{address.netloc}"
        kwargs["allow_redirects"] = False
        if self.output_url and str(url) == self.output_url:
            assert verb == "GET" and self.task and not self.original
            assert not any(key.lower() == "authorization" for key in session.headers)
            assert not any(key.lower() == "authorization" for key in (kwargs.get("headers") or {}))
            if self.live:
                kwargs["proxy"] = self.proxy
            response = await self.forward(session, method, url, *args, **kwargs)
            response.raise_for_status()
            raw = await response.read()
            with Image.open(BytesIO(raw)) as image:
                ext = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[image.format]
                size = list(image.size)
                image.verify()
            artifact = self.out / f"supplier-crop-result.{ext}"
            with artifact.open("xb") as file:
                file.write(raw)
            self.original = {"sha256": sha256(raw).hexdigest(), "pixels": size, "bytes": len(raw), "file": artifact.name}
            self.record("supplier_original", **self.original)
            return response
        if origin != self.base:
            assert address.scheme == "http" and address.hostname == "127.0.0.1", "Foreign request was blocked"
            return await self.delegate(session, method, url, *args, **kwargs)
        assert not (address.query or address.fragment or address.username or address.password)
        if self.live:
            kwargs["proxy"] = self.proxy
            kwargs["headers"] = {**(kwargs.get("headers") or {}), "Authorization": "Bearer " + self.key}
        if verb == "GET" and path in {MODELS, BALANCE}:
            assert kwargs.get("json") is None and kwargs.get("data") is None
            return await self.forward(session, method, url, *args, **kwargs)
        if verb == "POST" and path == PRICE:
            assert not self.prices and not self.confirmed and kwargs.get("json") == self.quote_body()
            response = await self.forward(session, method, url, *args, **kwargs)
            await self.record_price(response, "native_price")
            return response
        if verb == "POST" and path == UPLOAD:
            [(properties, _, raw)] = kwargs["data"]._fields
            assert properties["name"] == "file" and isinstance(raw, bytes) and sha256(raw).hexdigest() == self.crop_hash
            await self.before_crop_upload()
            self.upload_count += 1
            self.record("one_crop_upload_attempt", sha256=self.crop_hash, bytes=len(raw))
            response = await self.forward(session, method, url, *args, **kwargs)
            response.raise_for_status()
            self.uploaded_url = (await response.json(content_type=None))["data"]["download_url"]
            self.official_url(self.uploaded_url)
            self.record("crop_upload_accepted", http=response.status)
            return response
        if verb == "POST" and path == f"/api/v3/{self.model}":
            self.current_release()
            assert self.confirmed and self.uploaded_url and self.upload_count == 1 and self.submit_count == 0
            assert self.prices == [self.amount, self.amount] and self.marker.exists()
            body = kwargs["json"]
            assert {key: value for key, value in body.items() if key != "prompt"} == {**self.tier, "images": [self.uploaded_url]}
            assert sha256(body["prompt"].encode()).hexdigest() == self.prompt_sha
            self.submit_count += 1
            self.record("one_generation_attempt", sku=self.model, provider_prompt_sha256=self.prompt_sha)
            response = await self.forward(session, method, url, *args, **kwargs)
            response.raise_for_status()
            self.task = (await response.json(content_type=None))["data"]["id"]
            assert re.fullmatch(r"[A-Za-z0-9_-]{1,128}", self.task)
            self.record("generation_accepted", task=self.task, http=response.status)
            return response
        if verb == "GET" and self.task and path == f"/api/v3/predictions/{self.task}/result":
            response = await self.forward(session, method, url, *args, **kwargs)
            response.raise_for_status()
            result = (await response.json(content_type=None))["data"]
            assert result["id"] == self.task
            if result["status"] == "completed":
                [asset] = result["outputs"]
                self.official_url(asset)
                assert self.output_url in (None, asset)
                self.output_url = asset
            self.record("task_status", task=self.task, status=result["status"])
            return response
        raise AssertionError("Unexpected external request for one inpaint crop")
