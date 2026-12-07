"""One explicitly approved, reference-free image submit to a loopback fixture."""

import asyncio
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from time import monotonic
from urllib.parse import urlsplit

import aiohttp
from PIL import Image

from ComfyArt.api import chat_store, wavespeed
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider


def read_official_quote(path, scenario):
    """Read a previously canceled quote without invoking a provider."""
    raw = Path(path).read_bytes()
    receipt = json.loads(raw)
    assert receipt["supplier_mode"] == "official" and receipt["verified"] and receipt["official_price"]
    assert all(receipt[key] == scenario[key] for key in
               ("pins", "stage", "role", "brief_sha256", "prompt_sha256", "intake_answers"))
    assert receipt["expected_model"] == scenario["model"] and receipt["expected_price_input"] == scenario["tier"]
    assert all(receipt[key] == 0 for key in
               ("supplier_uploads", "supplier_submits", "uploaded_refs", "canvas_images", "stage_two_quotes"))
    assert receipt["browser_jobs"] == receipt["supplier_blocked"] == receipt["fallback_blocks"] == []
    assert Decimal(receipt["wallet_delta_usd"]) == 0 and receipt["price_attempts"] == 1
    quote, cancel = receipt["native_quote"], receipt["cancel"]
    assert quote["price_state"] == "quote" and len(quote["lines"]) == 1
    assert cancel == {"ask_id": quote["ask_id"], "http": 202, "selected": ["cancel"]}
    [price] = receipt["prices"]
    assert price["model"] == scenario["model"] and price["parameters"] == scenario["tier"] and price["http"] == 200
    amount = Decimal(price["amount_usd"])
    assert amount.is_finite() and amount > 0 and amount == Decimal(str(receipt["quote_total_usd"]))
    return {"sha256": sha256(raw).hexdigest(), "amount_usd": str(amount), "native_total_label": quote["total"],
            "expires_at": quote["expires_at"]}


class OneImageFence:
    def __init__(self, monkeypatch, out, scenario, historical_quote=None, delay_seconds=0, marker_path=None):
        self.scenario = scenario
        self.historical_quote = historical_quote
        self.marker = marker_path or Path(out) / "single-submit-attempt.json"
        assert not self.marker.exists()
        self.origin = urlsplit(wavespeed._base()).netloc
        assert urlsplit(wavespeed._base()).hostname == "127.0.0.1"
        self.audit = []
        self.priced = False
        self.confirmation = self.task = self.output_url = self.original = None
        self.quote_chat = None
        self.delay_seconds = delay_seconds
        self.wait_started = self.delay_released = None
        self.forward = aiohttp.ClientSession._request
        native_confirm = LocalLlmProvider._confirm_plan

        async def confirm(provider, spec, turn, handle, **kwargs):
            assert self.priced and not self.confirmation and not self.marker.exists()
            assert spec["kind"] == "plan_quote" and spec["price_state"] == "quote"
            assert len(spec["lines"]) == 1
            assert spec["lines"][0]["text"].startswith(self.scenario["role"])
            if self.historical_quote:
                assert spec["total"] == self.historical_quote["native_total_label"]
            self.quote_chat = turn.chat_id
            decision = await native_confirm(provider, spec, turn, handle, **kwargs)
            if decision == "start":
                ask_id = spec["confirmation_id"]
                assert ask_id
                [ask] = [block for item in chat_store.list_messages(turn.chat_id)
                         for block in item.get("blocks", []) if block.get("ask_id") == ask_id]
                assert ask["kind"] == "plan_quote" and ask["status"] == "answered" and ask["selected"] == ["start"]
                self.check_release(ask_id)
                self.confirmation = ask_id
                self.audit.append({"event": "native_start", "ask_id": ask_id})
            return decision

        async def request(session, method, url, *args, **kwargs):
            return await self.request(session, method, url, *args, **kwargs)

        monkeypatch.setattr(LocalLlmProvider, "_confirm_plan", confirm)
        monkeypatch.setattr(aiohttp.ClientSession, "_request", request)

        if delay_seconds:
            native_renew = SqliteRunStore.renew_lease

            def renew_lease(store, run_id, owner, ttl, **kwargs):
                held = native_renew(store, run_id, owner, ttl, **kwargs)
                if self.wait_started is not None and self.delay_released is None:
                    self.audit.append({"event": "lease_renewal", "held": held, "ttl_seconds": ttl,
                                       "seconds_since_result_wait": round(monotonic() - self.wait_started, 3)})
                return held

            monkeypatch.setattr(SqliteRunStore, "renew_lease", renew_lease)

    def check_release(self, ask_id):
        return None

    def reserve(self):
        assert self.confirmation
        record = {"source_count": 0, "scenario": self.scenario["scenario"],
                  "pins": self.scenario["pins"], "model": self.scenario["model"], "tier": self.scenario["tier"],
                  "ask_id": self.confirmation, "prompt_sha256": self.scenario["prompt_sha256"]}
        if self.historical_quote:
            record["official_quote_sha256"] = self.historical_quote["sha256"]
        with self.marker.open("x") as file:
            json.dump(record, file, ensure_ascii=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())

    async def request(self, session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        assert address.scheme == "http" and address.hostname in {"127.0.0.1", "localhost", "::1"}
        kwargs["allow_redirects"] = False
        if address.netloc != self.origin:
            return await self.forward(session, method, url, *args, **kwargs)
        verb, path = method.upper(), address.path
        model, tier = self.scenario["model"], self.scenario["tier"]
        assert not (address.query or address.fragment or address.username)

        if verb == "GET" and path in {"/api/v3/models", "/api/v3/balance"}:
            return await self.forward(session, method, url, *args, **kwargs)

        if verb == "POST" and path in {"/api/v3/model/price", "/api/v3/" + model}:
            body = kwargs.get("json") or json.loads(kwargs["data"])
            if path.endswith("/model/price"):
                assert not self.priced and self.confirmation is None and not self.marker.exists()
                assert body == {"model_id": model, "input": tier}
                self.priced = True
                self.audit.append({"event": "loopback_price", "model": model, "tier": tier})
                response = await self.forward(session, method, url, *args, **kwargs)
                response.raise_for_status()
                if self.historical_quote:
                    amount = Decimal(str(wavespeed._official_price_amount(await response.json())))
                    assert amount == Decimal(self.historical_quote["amount_usd"])
                return response

            assert self.priced and self.confirmation
            assert {key: value for key, value in body.items() if key != "prompt"} == tier
            prompt = body["prompt"]
            assert not re.search(r"(?:https?://|data:image|\b[0-9a-f]{64}\b)", prompt, re.IGNORECASE)
            assert sha256(prompt.encode()).hexdigest() == self.scenario["prompt_sha256"]
            self.reserve()
            self.audit.append({"event": "loopback_attempt", "source_count": 0, "raw_url_input_count": 0,
                               "literal_hash_input_count": 0, "ask_id": self.confirmation})
            response = await self.forward(session, method, url, *args, **kwargs)
            response.raise_for_status()
            self.task = (await response.json())["data"]["id"]
            assert re.fullmatch(r"task[1-9][0-9]*", self.task)
            self.audit.append({"event": "loopback_accepted", "task": self.task})
            return response

        if verb == "GET" and self.task and path == f"/api/v3/predictions/{self.task}/result":
            if self.delay_seconds and self.delay_released is None:
                if self.wait_started is None:
                    self.wait_started = monotonic()
                    self.audit.append({"event": "result_wait_started", "seconds_requested": self.delay_seconds})
                await asyncio.sleep(max(0, self.wait_started + self.delay_seconds - monotonic()))
                if self.delay_released is None:
                    self.delay_released = monotonic()
                    self.audit.append({"event": "result_wait_completed",
                                       "seconds_waited": round(self.delay_released - self.wait_started, 3)})
            response = await self.forward(session, method, url, *args, **kwargs)
            response.raise_for_status()
            job = (await response.json())["data"]
            assert job["id"] == self.task
            if job["status"] == "completed":
                [output] = job["outputs"]
                result = urlsplit(output)
                assert result.scheme == "http" and result.netloc == self.origin and not (result.query or result.fragment)
                assert self.output_url in {None, output}
                self.output_url = output
            return response

        if verb == "GET" and str(url) == self.output_url:
            response = await self.forward(session, method, url, *args, **kwargs)
            response.raise_for_status()
            raw = await response.read()
            with Image.open(BytesIO(raw)) as image:
                assert image.format == "PNG" and list(image.size) == self.scenario["pixels"]
            artifact = {"bytes": len(raw), "pixels": self.scenario["pixels"], "sha256": sha256(raw).hexdigest()}
            if self.original is not None:
                assert artifact == self.original
            self.original = artifact
            return response

        raise AssertionError(f"unexpected loopback supplier action {verb} {path}")
