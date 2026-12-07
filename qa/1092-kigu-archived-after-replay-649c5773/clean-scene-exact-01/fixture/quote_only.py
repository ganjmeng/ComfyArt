"""Read-only, evidence-bound one-price transport for a native Cancel."""

from decimal import Decimal
import os
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp

from ComfyArt.api import wavespeed
from quote_transport import BALANCE, ORIGIN, PRICE, QuoteFence


async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(wavespeed._base() + BALANCE) as entry:
            entry.raise_for_status()
            return Decimal(str((await entry.json())["data"]["balance"]))


def install(monkeypatch, out, scenario, scenario_sha, *, official):
    if official:
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)
    underlying = aiohttp.ClientSession._request
    rejected = []

    async def local_only(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if address.scheme != "http" or address.hostname != "127.0.0.1":
            rejected.append("non_loopback")
            raise AssertionError("Unexpected non-loopback request")
        kwargs["allow_redirects"] = False
        return await underlying(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", local_only)
    fence = QuoteFence(out, wavespeed._base(), official=official, model=scenario["model"], ratio="1:1", refs=False)
    fence.expected = dict(scenario["tier"])
    fence.install(monkeypatch)
    fenced = aiohttp.ClientSession._request
    marker = Path(__file__).with_name(f"official-price-dispatched.{scenario['pins']['head']}.{scenario_sha}")
    attempts = []

    async def one_exact_price(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if method.upper() == "POST" and (address.scheme, address.netloc, address.path) == (
            fence.origin.scheme, fence.origin.netloc, PRICE
        ):
            assert not attempts and not address.query and not address.fragment
            assert kwargs.get("json") == {"model_id": scenario["model"], "input": scenario["tier"]}
            if official:
                with marker.open("x") as reserved:
                    reserved.write(f"{scenario_sha}\n")
                    reserved.flush()
                    os.fsync(reserved.fileno())
            attempts.append("price")
        return await fenced(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", one_exact_price)
    return fence, attempts, rejected
