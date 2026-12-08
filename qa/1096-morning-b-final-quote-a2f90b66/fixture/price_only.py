"""Permit one Morning Isle Final price lookup and no supplier media requests."""
from decimal import Decimal
from urllib.parse import urlsplit

from aiohttp import ClientSession
from ComfyArt.api import wavespeed
from before_transport import write_once
from continuation import BOARD_SHA, MODEL, PINS, TIER
from quote_transport import BALANCE, MODELS, ORIGIN, PRICE, QuoteFence


def install(monkeypatch, out, marker, official):
    assert __debug__ and not marker.exists()
    if official:
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)
    destination = wavespeed._base()
    original = ClientSession._request
    fence = QuoteFence(out, destination, official=official, model=MODEL, ratio="21:9", refs=True)
    fence.expected = TIER
    attempted, blocked = [], []

    def reject(label):
        blocked.append(label)
        fence.record("blocked", reason=label)
        raise ValueError(label)

    async def loopback_only(session, method, uri, *args, **kwargs):
        url = urlsplit(str(uri))
        if url.scheme != "http" or url.hostname != "127.0.0.1" or url.username or url.password:
            reject("unexpected non-loopback traffic")
        kwargs.pop("proxy", None)
        kwargs["allow_redirects"] = False
        return await original(session, method, uri, *args, **kwargs)

    monkeypatch.setattr(ClientSession, "_request", loopback_only)
    fence.install(monkeypatch)
    fenced = ClientSession._request

    async def exact(session, method, uri, *args, **kwargs):
        url = urlsplit(str(uri))
        if f"{url.scheme}://{url.netloc}" == destination:
            if url.query or url.fragment or url.username or url.password:
                reject("unexpected supplier endpoint fields")
            action = (method.upper(), url.path)
            if action == ("POST", PRICE):
                if attempted or marker.exists():
                    reject("second price attempt")
                body = {"model_id": MODEL, "input": TIER}
                if kwargs.get("json") != body or kwargs.get("data") is not None:
                    reject("unexpected Final price body")
                write_once(marker, {"mode": "official" if official else "dry", "pins": PINS,
                                    "reference_sha256": BOARD_SHA, "request": body})
                attempted.append("price")
            elif action not in {("GET", BALANCE), ("GET", MODELS)}:
                reject("supplier media disabled for Final preflight")
        return await fenced(session, method, uri, *args, **kwargs)

    monkeypatch.setattr(ClientSession, "_request", exact)
    return fence, attempted, blocked


async def balance():
    async with ClientSession() as session:
        async with session.get(wavespeed._base() + BALANCE, timeout=20) as response:
            response.raise_for_status()
            data = await response.json(content_type=None)
    amount = Decimal(str(data["data"]["balance"]))
    assert amount.is_finite()
    return amount
