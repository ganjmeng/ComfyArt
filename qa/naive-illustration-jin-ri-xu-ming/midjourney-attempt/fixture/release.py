"""Bind one reviewed Naive Midjourney output to the existing single-image release."""
import asyncio
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from time import time
from urllib.parse import urlsplit
from uuid import uuid4
from xml.etree.ElementTree import parse

from ComfyArt.api import chat_store
from board_price_only import reserve
from released_one_image import ReleasedOneImage
from transport import PRICE_BODY

AMOUNT = Decimal("0.10")
CANCEL_SHA = "9c79a28d0133a10815842fd500a5e9b048c02d70424501f56121542bcc94c1f2"
PROMPT_SHA = "9eb4a7a319eb9926d12ee47c630ab516175deac64d989b6ca07b2c867557d2a9"


def scope_receipt(path, pins, brief):
    raw = path.read_bytes()
    assert sha256(raw).hexdigest() == CANCEL_SHA
    row = json.loads(raw)
    [suite] = parse(path.with_name("browser.xml")).getroot().findall("testsuite")
    assert suite.get("tests") == "1" and all(suite.get(k) == "0" for k in ("failures", "errors", "skipped"))
    assert row["verified"] and row["mode"] == "official" and row["pins"] == pins
    assert row["native_send"]["text"] == brief and row["native_send"]["preset"]["id"] == "line"
    assert row["source_count"] == 0 and row["safe_setting_credits"] == 0
    assert row["price_request"] == PRICE_BODY and row["native_cancel_http"] == 202
    assert row["cancel_stop"] == "user_stop:quote_declined"
    assert row["supplier_submits"] == row["supplier_uploads"] == row["native_starts"] == 0
    assert not row["supplier_rejected"] and not row["browser_write_rejected"]
    [charge] = row["supplier_price_receipts"]
    assert charge["http"] == 200 and Decimal(charge["amount_usd"]) == AMOUNT
    assert row["native_quote"]["price_state"] == "quote" and row["native_quote"]["total"] == "10 积分"
    return {"sha256":CANCEL_SHA, "amount_usd":"0.10", "native_total_label":row["native_quote"]["total"]}


class NaiveRelease(ReleasedOneImage):
    def __init__(self, monkeypatch, out, pins, quote, mirror, *, live, marker, proxy):
        assert __debug__ and not marker.exists() and not marker.with_suffix(".accepted.json").exists()
        scenario = {"pins":pins, "scenario":"naive-coffee-cube-zh-v1-line", "stage":1, "role":"生成图像",
                    "model":PRICE_BODY["model_id"], "tier":PRICE_BODY["input"], "prompt_sha256":PROMPT_SHA}
        super().__init__(monkeypatch, out, scenario, quote, mirror, live=live, marker=marker, maximum=AMOUNT, proxy=proxy)

    async def await_release(self, pending):
        [native] = [block for item in chat_store.list_messages(self.quote_chat)
                    for block in item.get("blocks", [])
                    if block.get("kind") == "plan_quote" and block.get("status") == "pending"]
        assert native == pending and self.price_count == 1 and self.opening >= AMOUNT and not self.marker.exists()
        assert native["total"] == self.historical_quote["native_total_label"]
        local_deadline = time()+180
        deadline = min(local_deadline, native.get("expires_at", local_deadline))
        assert time() < deadline
        challenge = {**self.scenario, "mode":"live" if self.live else "simulate", "nonce":uuid4().hex,
                     "ask_id":native["ask_id"], "expires_at":deadline, "source_count":0, "output_count":1,
                     "supplier_usd":str(self.amount), "official_quote_sha256":self.historical_quote["sha256"]}
        reserve(self.out/"review-ready.json",challenge)
        if self.live:
            accepted = self.out/"release.json"
            while not accepted.is_file():
                assert time() < deadline, "Reviewed quote expired without approval"
                await asyncio.sleep(0.2)
            assert not accepted.is_symlink() and json.loads(accepted.read_bytes()) == challenge
        self.release = challenge
        self.check_release(native["ask_id"])
        self.record("released" if self.live else "simulated_release",ask_id=native["ask_id"],source_count=0)

    def reserve(self):
        assert self.confirmation and self.release
        reserve(self.marker, {"event":"one_naive_image_attempt_reserved", "challenge":self.release,
                              "exact_price_body":PRICE_BODY, "source_count":0, "output_count":1})

    def reserve_accepted(self):
        assert self.task and self.confirmation
        reserve(self.marker.with_suffix(".accepted.json"), {"event":"supplier_task_accepted", "task":self.task,
                "exact_head":self.scenario["pins"]["head"], "ask_id":self.confirmation,
                "prompt_sha256":PROMPT_SHA, "amount_usd":str(self.amount)})

    async def request(self, session, method, uri, *args, **kwargs):
        address = urlsplit(str(uri))
        if address.scheme == "https" and (address.netloc, method.upper(), address.path) in {
            ("api.deepseek.com", "GET", "/models"),
            ("api.deepseek.com", "POST", "/chat/completions"),
            ("llm.wavespeed.ai", "GET", "/v1/models"),
        } and not (address.query or address.fragment or address.username or address.password):
            return await self.forward(session, method, uri, *args, **kwargs)
        if f"{address.scheme}://{address.netloc}" == self.destination and method.upper() == "POST":
            pricing_path = address.path == "/api/v3/model/price"
            if not pricing_path:
                body = kwargs.get("json") or json.loads(kwargs.get("data") or "{}")
                self.record("dispatch_contract_check",path=address.path,scalar_keys=sorted(body),
                            aspect_ratio=body.get("aspect_ratio"),
                            prompt_sha256=sha256(str(body.get("prompt") or "").encode()).hexdigest())
        return await super().request(session, method, uri, *args, **kwargs)
