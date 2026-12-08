"""Exact quote and single-static supplier fences for the pinned PULSE 09 replay."""

from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp

from ComfyArt.api import wavespeed
from before_transport import require, write_once
from kigu_after_release_boundary import ReleasedOneImage
from quote_transport import BALANCE, MODELS, ORIGIN, PRICE, QuoteFence


MODEL = "openai/gpt-image-2.6-sunburst/text-to-image"
ROLE = "静态主视觉"
TIER = {"resolution": "2k", "aspect_ratio": "9:16"}
MAXIMUM = Decimal("0.35")
PINS = {
    "head": "3bd24bff56046a94ceac3e2f9fb6087ba595fd8d",
    "tree": "18ea7ef445af0dc574c78628e89d2f9385446ce5",
    "dist": "cc3183c73b6414f593c4800dffbde3998be3e3f0",
}
ZERO_FIELDS = ("native_starts", "confirmed_job_posts", "supplier_uploads",
               "supplier_submits", "uploaded_refs", "canvas_images", "stage_two_quotes")


def validate_scenario(scenario):
    require(__debug__, "Use regular Python for the supplier fence")
    require(
        (scenario["pins"], scenario["stage"], scenario["role"], scenario["model"], scenario["tier"])
        == (PINS, 1, ROLE, MODEL, TIER),
        "Unexpected PULSE static scenario",
    )


def install_quote_only(monkeypatch, out, scenario, *, official, marker):
    validate_scenario(scenario)
    marker = Path(marker)
    require(not marker.exists(), "PULSE price call already reserved")
    if official:
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)
    original = aiohttp.ClientSession._request
    attempted, rejected = [], []

    def block(reason):
        rejected.append(reason)
        fence.record("blocked", reason=reason)
        raise ValueError(reason)

    async def local_only(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if address.scheme != "http" or address.hostname != "127.0.0.1" or address.username or address.password:
            block("Unexpected non-loopback operation")
        kwargs["allow_redirects"] = False
        kwargs.pop("proxy", None)
        return await original(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", local_only)
    fence = QuoteFence(Path(out), wavespeed._base(), official=official, model=MODEL, ratio="9:16", refs=False)
    fence.install(monkeypatch)
    fenced = aiohttp.ClientSession._request

    async def guard(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if (address.scheme, address.netloc) == (fence.origin.scheme, fence.origin.netloc):
            if address.query or address.fragment or address.username or address.password:
                block("Unexpected supplier URL parameters")
            operation = method.upper(), address.path
            if operation == ("POST", PRICE):
                if attempted or marker.exists():
                    block("Duplicate initial price call")
                if kwargs.get("json") != {"model_id": MODEL, "input": TIER} or kwargs.get("data") is not None:
                    block("Unexpected static price parameters")
                write_once(marker, {"event": "price_attempt", "pins": PINS,
                                    "prompt_sha256": scenario["prompt_sha256"], "tier": TIER})
                attempted.append("price")
            elif operation not in {("GET", BALANCE), ("GET", MODELS)}:
                fence.blocked.append({"method": method.upper(), "path": address.path})
                block("Quote-only mode forbids supplier media")
        return await fenced(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", guard)
    return fence, attempted, rejected


async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(wavespeed._base() + BALANCE) as response:
            require(response.status == 200, "Could not read supplier balance")
            amount = Decimal(str((await response.json(content_type=None))["data"]["balance"]))
            require(amount.is_finite() and amount >= 0, "Invalid supplier balance")
            return amount


def verify_cancel(path, scenario, *, official, expected_sha256=None):
    validate_scenario(scenario)
    raw = Path(path).read_bytes()
    digest = sha256(raw).hexdigest()
    require(not official or bool(expected_sha256) and digest == expected_sha256,
            "Official PULSE quote requires its separately approved receipt digest")
    receipt = json.loads(raw)
    require(receipt["verified"] is True and receipt["official_price"] is official, "Quote receipt mode mismatch")
    for key in ("pins", "stage", "role", "model", "tier", "brief_sha256", "prompt_sha256", "intake_answers"):
        require(receipt[key] == scenario[key], "Quote receipt disagrees with " + key)
    require(all(receipt[key] == 0 for key in ZERO_FIELDS) and receipt["source_count"] == 0,
            "Cancel evidence shows unexpected media activity")
    require(not any(receipt[key] for key in ("browser_jobs", "supplier_blocked", "fallback_blocks")),
            "Cancel evidence shows blocked operations")
    require(receipt["price_attempts"] == 1 and Decimal(receipt["wallet_delta_usd"]) == 0,
            "Cancel evidence has incorrect price accounting")
    quote = receipt["native_quote"]
    require(quote["status"] == "pending" and quote["price_state"] == "quote" and len(quote["lines"]) == 1
            and quote["lines"][0]["text"].startswith(ROLE), "Expected one exact static quote")
    require(receipt["cancel"] == {"ask_id": quote["ask_id"], "http": 202, "selected": ["cancel"]},
            "Expected native Cancel on the same quote")
    [priced] = receipt["prices"]
    amount = Decimal(priced["amount_usd"])
    require(priced["http"] == 200 and priced["model"] == MODEL and priced["parameters"] == TIER
            and amount.is_finite() and 0 < amount <= MAXIMUM and amount == Decimal(receipt["quote_total_usd"]),
            "Quote amount disagreed or exceeds the frozen cap")
    return {"sha256": digest, "amount_usd": str(amount), "native_total_label": quote["total"],
            "expires_at": quote["expires_at"], "official": official}


class PulseOneStill(ReleasedOneImage):
    def __init__(self, monkeypatch, out, scenario, quote, mirror, *, live, marker, maximum, proxy=None):
        validate_scenario(scenario)
        require(quote["official"] or not live, "The live static run requires an official Cancel receipt")
        require(maximum.is_finite() and 0 < maximum <= MAXIMUM, "Invalid PULSE static ceiling")
        self.initial_price_started = False
        self.accepted_marker = Path(marker).with_name(Path(marker).name + ".accepted")
        require(not self.accepted_marker.exists(), "A PULSE supplier task was already accepted")
        super().__init__(monkeypatch, out, scenario, quote, mirror, live=live, marker=Path(marker),
                         maximum=maximum, proxy=proxy)

    def reserve(self):
        require(self.confirmation, "A native Start is required before reserving the static job")
        write_once(self.marker, {
            "event": "generation_attempt_reserved", "pins": PINS, "model": MODEL, "tier": TIER,
            "ask_id": self.confirmation, "source_count": 0, "prompt_sha256": self.scenario["prompt_sha256"],
            "official_quote_sha256": self.historical_quote["sha256"],
        })

    def record(self, event, **fields):
        if event == "generation_accepted":
            write_once(self.accepted_marker, {"event": event, "task": fields["task"], "pins": PINS})
        super().record(event, **fields)

    async def request(self, session, method, url, *args, **kwargs):
        if method.upper() == "POST" and str(url) == self.destination + PRICE:
            require(not self.initial_price_started and kwargs.get("json") == {"model_id": MODEL, "input": TIER},
                    "Unexpected initial static price call")
            self.initial_price_started = True
        return await super().request(session, method, url, *args, **kwargs)
