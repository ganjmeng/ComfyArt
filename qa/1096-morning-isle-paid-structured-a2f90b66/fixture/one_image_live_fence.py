"""Opt-in provider boundary for a single approved reference-free QA image."""

import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shlex
from time import time
from urllib.parse import urlsplit

import aiohttp
from PIL import Image

import test_banner_replay as replay
from ComfyArt.api import chat_store, wavespeed
from one_image_fence import OneImageFence


ORIGIN = "https://api.wavespeed.ai"
PRICE = "/api/v3/model/price"
BALANCE = "/api/v3/balance"
RAW_REQUEST = aiohttp.ClientSession._request


def credential(auth_file):
    path = Path(auth_file)
    stat = path.stat()
    assert not path.is_symlink() and stat.st_uid == os.getuid() and stat.st_mode & 0o077 == 0
    for line in path.read_text().splitlines():
        name, separator, value = line.strip().removeprefix("export ").partition("=")
        if separator and name.strip() == "WAVESPEED_API_KEY":
            [key] = shlex.split(value, comments=True)
            assert key
            return key
    raise ValueError("The protected credentials file has no WaveSpeed assignment")


class OneImageLiveFence(OneImageFence):
    def __init__(self, monkeypatch, out, scenario, quote, mirror, *, auth_file, marker, maximum, proxy=None):
        assert time() < quote["expires_at"]
        self.amount = Decimal(quote["amount_usd"])
        assert Decimal(0) < self.amount <= maximum < Decimal("Infinity")
        super().__init__(monkeypatch, out, scenario, quote)
        self.out, self.mirror = Path(out), mirror
        self.key = credential(auth_file)
        self.upstream = RAW_REQUEST
        self.proxy = proxy
        self.marker = Path(marker)
        assert self.marker.parent.is_dir() and not self.marker.exists()
        self.price_count = 0
        self.release = self.opening = None
        original_download = wavespeed._download
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)

        async def download(_session, task, index, url):
            assert task == self.task and index == 0 and str(url) == self.output_url
            async with aiohttp.ClientSession() as clean:
                return await original_download(clean, task, index, url)

        monkeypatch.setattr(wavespeed, "_download", download)

    def record(self, event, **fields):
        entry = {"event": event, **fields}
        self.audit.append(entry)
        with (self.out / "supplier-ledger.jsonl").open("a") as ledger:
            ledger.write(json.dumps(entry, ensure_ascii=False) + "\n")

    async def balance(self):
        async with aiohttp.ClientSession() as session:
            async with session.get(ORIGIN + BALANCE) as response:
                assert response.status == 200
                amount = Decimal(str((await response.json())["data"]["balance"]))
                assert amount.is_finite() and amount >= 0
                return amount

    async def wait_for_release(self):
        assert self.price_count == 1 and not self.task and self.opening >= self.amount
        [quote] = [block for msg in chat_store.list_messages(self.quote_chat) for block in msg.get("blocks", [])
                   if block.get("kind") == "plan_quote" and block.get("status") == "pending"]
        assert quote["total"] == self.historical_quote["native_total_label"]
        expires = min(quote["expires_at"], self.historical_quote["expires_at"])
        challenge = {"pins": self.scenario["pins"], "ask_id": quote["ask_id"],
                     "model": self.scenario["model"], "tier": self.scenario["tier"],
                     "role": self.scenario["role"], "source_count": 0,
                     "prompt_sha256": self.scenario["prompt_sha256"],
                     "official_quote_sha256": self.historical_quote["sha256"],
                     "supplier_usd": str(self.amount), "expires_at": expires}
        with (self.out / "review-ready.json").open("x") as file:
            json.dump(challenge, file, indent=2, ensure_ascii=False)
            file.write("\n")
        release = self.out / "release.json"
        deadline = min(expires, time() + 230)
        while not release.is_file():
            assert time() < deadline, "No matching release before deadline"
            await asyncio.sleep(0.2)
        assert time() < deadline and not release.is_symlink()
        assert json.loads(release.read_bytes()) == challenge, "Release does not match the pending native quote"
        self.release = challenge
        self.record("released", ask_id=quote["ask_id"], official_quote_sha256=challenge["official_quote_sha256"])

    def check_release(self, ask_id):
        assert self.release and self.release["ask_id"] == ask_id and time() < self.release["expires_at"]

    async def request(self, session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        assert not address.username and not address.fragment
        kwargs["allow_redirects"] = False
        verb, path = method.upper(), address.path
        if address.scheme == "http" and address.hostname in {"127.0.0.1", "localhost", "::1"}:
            kwargs.pop("proxy", None)
            return await self.forward(session, method, url, *args, **kwargs)

        if self.output_url and str(url) == self.output_url:
            assert verb == "GET" and self.task and not self.original
            assert not any(key.lower() == "authorization" for key in session.headers)
            assert not any(key.lower() == "authorization" for key in (kwargs.get("headers") or {}))
            kwargs["proxy"] = self.proxy
            try:
                response = await self.upstream(session, method, url, *args, **kwargs)
                assert response.status == 200, "Result download did not return HTTP 200"
                raw = await response.read()
            except aiohttp.ClientError:
                raise RuntimeError("Supplier result download failed") from None
            with Image.open(BytesIO(raw)) as image:
                assert image.format == "PNG"
                pixels = list(image.size)
                image.verify()
            with (self.out / "supplier-original.png").open("xb") as file:
                file.write(raw)
            self.original = {"bytes": len(raw), "pixels": pixels, "sha256": sha256(raw).hexdigest()}
            replay.BOARD_PIXELS = tuple(pixels)
            self.mirror["fixture_sha256"][0] = self.original["sha256"]
            self.record("supplier_original", **self.original)
            return response

        assert f"{address.scheme}://{address.netloc}" == ORIGIN and not address.query
        assert not kwargs.get("proxy")
        kwargs["proxy"] = self.proxy
        kwargs["headers"] = {**(kwargs.get("headers") or {}), "Authorization": "Bearer " + self.key}
        model, tier = self.scenario["model"], self.scenario["tier"]
        if verb == "GET" and path in {BALANCE, "/api/v3/models"}:
            response = await self.upstream(session, method, url, *args, **kwargs)
            assert response.status == 200
            return response

        if verb == "POST" and path in {PRICE, "/api/v3/" + model}:
            body = kwargs.get("json") or json.loads(kwargs["data"])
            if path == PRICE:
                assert self.price_count == 0 and not self.confirmation and not self.marker.exists()
                assert body == {"model_id": model, "input": tier}
                response = await self.upstream(session, method, url, *args, **kwargs)
                await self.record_price(response, model, tier)
                self.priced = True
                self.mirror["quotes"].append(body)
                return response

            assert self.confirmation and self.price_count == 1 and not self.marker.exists()
            self.check_release(self.confirmation)
            assert {key: value for key, value in body.items() if key != "prompt"} == tier
            prompt = body["prompt"]
            assert sha256(prompt.encode()).hexdigest() == self.scenario["prompt_sha256"]
            assert not re.search(r"(?:https?://|data:image|\b[0-9a-f]{64}\b)", prompt, re.IGNORECASE)

            self.reserve()
            async with self.forward_price(session, model, tier) as price_response:
                await self.record_price(price_response, model, tier)
            self.check_release(self.confirmation)
            self.record("generation_attempt", ask_id=self.confirmation, sources=0,
                        prompt_sha256=self.scenario["prompt_sha256"])
            response = await self.upstream(session, method, url, *args, **kwargs)
            assert response.status == 200
            self.task = (await response.json())["data"]["id"]
            assert re.fullmatch(r"[A-Za-z0-9_-]{1,128}", self.task)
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
                result = urlsplit(output)
                assert result.scheme == "https" and result.hostname and result.port in {None, 443}
                assert not (result.username or result.fragment) and self.output_url in {None, output}
                self.output_url = output
            return response
        raise AssertionError(f"Unexpected supplier path: {verb} {path}")

    async def record_price(self, response, model, tier):
        assert response.status == 200
        amount = Decimal(str(wavespeed._official_price_amount(await response.json())))
        assert amount == self.amount
        self.price_count += 1
        self.record("price" if self.price_count == 1 else "post_start_price_recheck",
                    model=model, tier=tier, amount_usd=str(amount))

    @asynccontextmanager
    async def forward_price(self, session, model, tier):
        response = await self.upstream(session, "POST", ORIGIN + PRICE, json={"model_id": model, "input": tier},
                                      headers={"Authorization": "Bearer " + self.key}, proxy=self.proxy,
                                      allow_redirects=False)
        async with response:
            yield response
