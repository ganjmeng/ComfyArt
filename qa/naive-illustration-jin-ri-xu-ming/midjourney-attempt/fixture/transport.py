"""Allow one exact zero-reference square price and no supplier writes."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree.ElementTree import parse

from aiohttp import ClientSession
from ComfyArt.api import wavespeed

from board_price_only import balance, reserve
from quote_transport import BALANCE, MODELS, ORIGIN, PRICE, QuoteFence

MODEL = "midjourney/text-to-image"
TIER = {"aspect_ratio": "1:1"}
PRICE_BODY = {"model_id": MODEL, "input": TIER}


def install(monkeypatch, output, pins, official):
    marker = None
    if official:
        receipt = Path(os.environ["NAIVE_DRY_GUARDED"])
        row = json.loads(receipt.read_bytes())
        [suite] = parse(receipt.with_name("browser.xml")).getroot().findall("testsuite")
        assert suite.get("tests") == "1" and all(suite.get(k) == "0" for k in ("failures", "errors", "skipped"))
        assert row["verified"] and row["pins"] == pins and row["mode"] == "guarded-dry"
        assert row["native_cancel_http"] == 202 and row["price_request"] == PRICE_BODY
        assert row["safe_setting_credits"] == 0 and row["supplier_submits"] == row["supplier_uploads"] == 0
        assert not row["browser_write_rejected"] and not row["supplier_rejected"]
        marker = Path(os.environ["NAIVE_OFFICIAL_MARKER"])
        assert not marker.exists()
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)

    fallback = ClientSession._request
    origin = wavespeed._base()
    fence = QuoteFence(output, origin, official=official, model=MODEL, ratio="1:1", refs=False)
    fence.expected = TIER
    price_requests, denied = [], []

    def reject(label):
        denied.append(label)
        fence.record("blocked", reason=label)
        raise ValueError(label)

    async def local_endpoints(session, method, uri, *args, **kwargs):
        address = urlsplit(str(uri))
        operation = address.netloc, method.upper(), address.path
        if address.scheme == "https" and operation in {
            ("api.deepseek.com", "GET", "/models"),
            ("api.deepseek.com", "POST", "/chat/completions"),
            ("llm.wavespeed.ai", "GET", "/v1/models"),
        } and not (address.query or address.fragment or address.username or address.password):
            # These exact requests are redirected to an in-process scripted model.
            return await fallback(session, method, uri, *args, **kwargs)
        if address.scheme != "http" or address.hostname != "127.0.0.1" or address.username or address.password:
            reject("unexpected external origin")
        kwargs.pop("proxy", None)
        kwargs["allow_redirects"] = False
        return await fallback(session, method, uri, *args, **kwargs)

    monkeypatch.setattr(ClientSession, "_request", local_endpoints)
    fence.install(monkeypatch)
    route = ClientSession._request

    async def exact(session, method, uri, *args, **kwargs):
        address = urlsplit(str(uri))
        if f"{address.scheme}://{address.netloc}" == origin:
            if address.query or address.fragment or address.username or address.password:
                reject("unexpected supplier endpoint fields")
            operation = method.upper(), address.path
            if operation == ("POST", PRICE):
                body = kwargs.get("json")
                if price_requests or marker and marker.exists():
                    reject("duplicate provider price call")
                if body != PRICE_BODY or kwargs.get("data") is not None:
                    fence.record("unmatched_read_only_price", body=body)
                    reject("unexpected model, size, or reference inputs")
                if marker:
                    reserve(marker, {"event":"one_naive_square_price", "pins":pins, "body":PRICE_BODY})
                price_requests.append(body)
            elif operation not in {("GET", MODELS), ("GET", BALANCE)}:
                reject("provider media/write blocked")
        return await route(session, method, uri, *args, **kwargs)

    monkeypatch.setattr(ClientSession, "_request", exact)
    return fence, price_requests, denied
