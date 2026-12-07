"""Pin one native Seedream edit quote and its single JPEG supplier boundary."""

import asyncio
from decimal import Decimal
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from time import time
from urllib.parse import urlsplit
from uuid import uuid4

import aiohttp
from PIL import Image

from ComfyArt.api import chat_store, wavespeed
from kigu_after_release_boundary import ReleasedOneImage
from quote_transport import BALANCE, MODELS, ORIGIN, PRICE, QuoteFence


MODEL = "bytedance/seedream-v4.5/edit"
SIZE = "2048*2048"
QUOTE_TIER = {"size": SIZE, "images": ["ref-1"]}
SOURCE_SHA256 = "b112ca2bd5587056cf6d1a1552e58f5fee4c3078c2f97a862f3f46ac7b1e9782"
AFTER_RECEIPT_SHA256 = "5a9f90a6b6732e0ac3e27ab14e3e1ad047c69ab6b2f9359936fe99a379097a69"
SCENARIO = "kigu-before-seedream-edit"
ROLE = "翻新前派生图"
UPLOAD = "/api/v3/media/upload/binary"
GENERATE = "/api/v3/" + MODEL
MAX_REFERENCE_BYTES = 10 * 1024 * 1024


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def validate_scenario(scenario):
    require(
        (scenario["model"], scenario["tier"], scenario["role"], scenario["stage"],
         scenario["after_source_sha256"], scenario["stage_one_receipt_sha256"])
        == (MODEL, QUOTE_TIER, ROLE, 2, SOURCE_SHA256, AFTER_RECEIPT_SHA256),
        "Unexpected Before scenario",
    )


def write_once(path, record):
    """Reserve an operation durably before a non-idempotent transfer."""
    path = Path(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        json.dump(record, output, ensure_ascii=False)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def install_quote_only(monkeypatch, out, scenario, scenario_sha, *, official, marker):
    """Allow exactly one exact price POST plus read-only supplier catalog/balance."""
    require(__debug__, "Use regular Python for the supplier fence")
    validate_scenario(scenario)
    marker = Path(marker)
    require(not marker.exists(), "Price attempt already reserved")
    if official:
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)
    original = aiohttp.ClientSession._request
    rejected = []
    attempts = []

    def reject(fence, label):
        rejected.append(label)
        fence.record("blocked", reason=label)
        raise ValueError(label)

    async def local_only(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if address.scheme != "http" or address.hostname != "127.0.0.1" or address.username or address.password:
            reject(fence, "unexpected non-loopback request")
        kwargs["allow_redirects"] = False
        kwargs.pop("proxy", None)
        return await original(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", local_only)
    fence = QuoteFence(Path(out), wavespeed._base(), official=official, model=MODEL, ratio="1:1", refs=True)
    fence.expected = {"size": SIZE, "images": ["ref-1"]}
    fence.install(monkeypatch)
    fenced = aiohttp.ClientSession._request

    async def one_exact_price(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        if (address.scheme, address.netloc) == (fence.origin.scheme, fence.origin.netloc):
            if address.query or address.fragment or address.username or address.password:
                reject(fence, "unexpected supplier URL")
            operation = method.upper(), address.path
            if operation == ("POST", PRICE):
                if attempts or marker.exists():
                    reject(fence, "duplicate price attempt")
                if kwargs.get("json") != {"model_id": MODEL, "input": QUOTE_TIER} or kwargs.get("data") is not None:
                    reject(fence, "unexpected supplier price body")
                write_once(marker, {"event": "price_attempt", "scenario_sha256": scenario_sha})
                attempts.append("price")
            elif operation not in {("GET", BALANCE), ("GET", MODELS)}:
                fence.blocked.append({"method": method.upper(), "path": address.path})
                reject(fence, "quote fence blocks all supplier media operations")
        return await fenced(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", one_exact_price)
    return fence, attempts, rejected


def verify_cancelled_quote(path, scenario, *, live, expected_sha256=None):
    """Read a frozen native Cancel receipt without making a provider request."""
    validate_scenario(scenario)
    raw = Path(path).read_bytes()
    digest = sha256(raw).hexdigest()
    require(not live or (expected_sha256 and digest == expected_sha256), "Official quote receipt SHA mismatch")
    receipt = json.loads(raw)
    require(
        receipt["verified"]
        and receipt["supplier_mode"] == ("official" if live else "dry")
        and receipt["official_price"] is live,
        "Quote receipt has the wrong verification mode",
    )
    for field in ("pins", "stage", "role", "model", "tier", "brief_sha256", "prompt_sha256", "intake_answers",
                  "after_source_sha256", "stage_one_receipt_sha256"):
        require(receipt[field] == scenario[field], "Quote receipt does not bind " + field)
    require(
        receipt["source_count"] == 1
        and receipt["expected_model"] == MODEL
        and receipt["expected_price_input"] == QUOTE_TIER,
        "Quote receipt does not bind one source and exact tier",
    )
    require(all(receipt[field] == 0 for field in
                ("native_starts", "confirmed_job_posts", "supplier_uploads", "supplier_submits", "stage_two_quotes")),
            "Cancel receipt shows a write after quoting")
    require(not any(receipt[field] for field in ("supplier_blocked", "browser_jobs", "fallback_blocks")),
            "Cancel receipt shows unexpected attempts")
    require(receipt["price_attempts"] == 1 and Decimal(receipt["wallet_delta_usd"]) == 0,
            "Cancel receipt shows the wrong attempts or balance delta")
    quote = receipt["native_quote"]
    require(quote["status"] == "pending" and quote["price_state"] == "quote" and len(quote["lines"]) == 1
            and quote["lines"][0]["text"].startswith(ROLE),
            "Expected one native price line")
    require(receipt["cancel"] == {"ask_id": quote["ask_id"], "http": 202, "selected": ["cancel"]},
            "Expected the same native ask to be cancelled")
    [price] = receipt["prices"]
    amount = Decimal(price["amount_usd"])
    require(
        price["http"] == 200 and price["model"] == MODEL and price["parameters"] == QUOTE_TIER
        and amount.is_finite() and amount > 0 and amount == Decimal(receipt["quote_total_usd"]),
        "The official and native quote amounts must match",
    )
    return {"sha256": digest, "amount_usd": str(amount), "native_total_label": quote["total"],
            "expires_at": quote["expires_at"], "live": live}


async def decode_jpeg(form, expected_sha256):
    """Validate the decoded sole multipart file and return bytes for a new form."""
    require(isinstance(form, aiohttp.FormData), "Expected aiohttp multipart form")
    payload = form()
    media_type = payload.headers.get("Content-Type", "")
    require(media_type.startswith("multipart/form-data;"), "Expected multipart file upload")
    raw = BytesIO()

    class BoundedMultipart:
        async def write(self, part):
            require(raw.tell() + len(part) <= MAX_REFERENCE_BYTES + 8192, "Multipart reference too large")
            raw.write(part)

    await payload.write(BoundedMultipart())
    message = BytesParser(policy=policy.default).parsebytes(
        b"Content-Type: " + media_type.encode("ascii") + b"\r\nMIME-Version: 1.0\r\n\r\n" + raw.getvalue()
    )
    require(message.is_multipart() and not message.defects, "Invalid multipart reference")
    files = list(message.iter_parts())
    require(len(files) == 1, "Expected exactly one multipart field")
    [file] = files
    require(
        not file.defects and file.get_content_disposition() == "form-data"
        and file.get_param("name", header="content-disposition") == "file" and file.get_filename()
        and file.get_content_type() == "image/jpeg" and not file.get("Content-Transfer-Encoding"),
        "Expected one JPEG file field",
    )
    data = file.get_payload(decode=True)
    require(data and len(data) <= MAX_REFERENCE_BYTES and sha256(data).hexdigest() == expected_sha256,
            "Multipart JPEG SHA mismatch")
    with Image.open(BytesIO(data)) as image:
        require(image.format == "JPEG", "Reference bytes do not encode JPEG")
        image.verify()
    return data


def attempt_status(marker):
    """Recover one-shot accounting locally without replaying a transfer."""
    marker = Path(marker)
    identity = {}
    statuses = {}
    events = (
        ("", "upload_attempt"), (".upload-accepted", "upload_accepted"),
        (".generation", "generation_attempt"), (".accepted", "generation_accepted"),
    )
    for suffix, expected in events:
        path = marker.with_name(marker.name + suffix)
        if not path.exists():
            statuses[expected] = False
            continue
        record = json.loads(path.read_bytes())
        require(record.pop("event") == expected, "Unexpected transfer status record")
        if expected == "generation_accepted":
            task = record.pop("task")
            require(isinstance(task, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", task),
                    "Invalid recorded supplier task")
            statuses["task"] = task
        if identity:
            require(record == identity, "Transfer status records have conflicting identities")
        else:
            identity = record
        statuses[expected] = True
    previous = True
    for _, event in events:
        require(previous or not statuses[event], "Transfer status chain has a gap")
        previous = statuses[event]
    return {**identity, **statuses}


class ReleasedOneReference(ReleasedOneImage):
    """Reuse native confirmation and result download with one exact paid edit input."""

    def __init__(self, monkeypatch, out, scenario, quote, mirror, *, live, marker, maximum, proxy=None):
        require(__debug__, "Use regular Python for the supplier fence")
        validate_scenario(scenario)
        require(quote["live"] is live, "Cancel receipt does not match supplier mode")
        require(maximum.is_finite() and 0 < Decimal(quote["amount_usd"]) <= maximum, "Quote exceeds approved ceiling")
        self.marker = Path(marker)
        prior = attempt_status(self.marker)
        require(not prior["upload_attempt"], "One Before transfer is already reserved")
        super().__init__(monkeypatch, Path(out), scenario, quote, mirror, live=live,
                         marker=self.marker, maximum=maximum, proxy=proxy)
        self.upload_url = None
        self.initial_price_started = self.upload_started = self.download_started = False

    async def await_release(self, pending):
        matches = [block for message in chat_store.list_messages(self.quote_chat) for block in message.get("blocks", [])
                   if block.get("kind") == "plan_quote" and block.get("status") == "pending"]
        require(len(matches) == 1, "Expected exactly one pending native Before quote")
        [native] = matches
        require(
            pending["ask_id"] == native["ask_id"] and self.price_count == 1 and self.opening is not None
            and self.opening >= self.amount and native["total"] == self.historical_quote["native_total_label"]
            and not self.marker.exists(),
            "Native Before quote or opening balance does not match",
        )
        expires = min(time() + 210, native["expires_at"])
        require(time() < expires, "Native Before quote already expired")
        challenge = {
            "pins": self.scenario["pins"], "scenario": SCENARIO,
            "mode": "live" if self.live else "simulate", "nonce": uuid4().hex,
            "ask_id": native["ask_id"], "role": ROLE, "stage": self.scenario["stage"],
            "model": MODEL, "tier": QUOTE_TIER, "source_count": 1, "after_source_sha256": SOURCE_SHA256,
            "stage_one_receipt_sha256": AFTER_RECEIPT_SHA256,
            "prompt_sha256": self.scenario["prompt_sha256"], "official_quote_sha256": self.historical_quote["sha256"],
            "supplier_usd": str(self.amount), "expires_at": expires,
        }
        write_once(self.out / "review-ready.json", challenge)
        if self.live:
            release = self.out / "release.json"
            while not release.is_file():
                require(time() < expires, "Native Before challenge expired before release")
                await asyncio.sleep(0.2)
            require(not release.is_symlink() and json.loads(release.read_bytes()) == challenge,
                    "Out-of-band release does not match the native Before challenge")
        self.release = challenge
        self.check_release(native["ask_id"])
        self.record("released" if self.live else "simulated_release", ask_id=native["ask_id"],
                    source_count=1, after_source_sha256=SOURCE_SHA256, quote_sha256=self.historical_quote["sha256"])

    def check_release(self, ask_id):
        require(self.release and self.release["ask_id"] == ask_id and time() < self.release["expires_at"],
                "Missing or expired release for native Before Start")

    async def record_price(self, response):
        require(response.status == 200, "Supplier price HTTP status was not 200")
        value = wavespeed._official_price_amount(await response.json(content_type=None))
        require(value is not None and Decimal(str(value)) == self.amount, "Supplier price drift")
        self.price_count += 1
        self.record("initial_native_price" if self.price_count == 1 else "post_start_price_recheck",
                    model=MODEL, tier=QUOTE_TIER, amount_usd=str(self.amount), http=response.status)

    def reserve(self, suffix="", event="upload_attempt", **fields):
        status = {
            "scenario": SCENARIO, "pins": self.scenario["pins"], "model": MODEL, "tier": QUOTE_TIER,
            "ask_id": self.confirmation, "source_count": 1, "after_source_sha256": SOURCE_SHA256,
            "stage_one_receipt_sha256": AFTER_RECEIPT_SHA256,
            "prompt_sha256": self.scenario["prompt_sha256"], "official_quote_sha256": self.historical_quote["sha256"],
        }
        path = self.marker.with_name(self.marker.name + suffix)
        write_once(path, {"event": event, **status, **fields})
        self.record(event, ask_id=self.confirmation, **fields)

    async def media_post(self, session, path, **body):
        try:
            return await self.upstream(
                session, "POST", self.destination + path, timeout=aiohttp.ClientTimeout(total=60),
                **self.request_options(), **body,
            )
        except (aiohttp.ClientError, TimeoutError):
            raise RuntimeError("Supplier transport interrupted after attempt reservation") from None

    async def upload(self, session, form):
        require(not self.upload_started and self.confirmation and self.price_count == 1 and not self.marker.exists(),
                "Upload requires one native Start and a fresh reservation")
        self.check_release(self.confirmation)
        self.upload_started = True
        data = await decode_jpeg(form, SOURCE_SHA256)
        price = await self.media_post(session, PRICE, json={"model_id": MODEL, "input": QUOTE_TIER})
        async with price:
            await self.record_price(price)
        require(await self.balance() == self.opening and self.opening >= self.amount,
                "Supplier balance changed between quote and upload")
        self.check_release(self.confirmation)
        self.reserve()
        canonical = aiohttp.FormData()
        canonical.add_field("file", data, filename="after.jpg", content_type="image/jpeg")
        response = await self.media_post(session, UPLOAD, data=canonical)
        try:
            require(response.status == 200, "Supplier upload HTTP status was not 200")
            result = await response.json(content_type=None)
            require(result.get("code") in (None, 200), "Supplier upload did not succeed")
            uploaded = result["data"]["download_url"]
            target = urlsplit(uploaded)
            require(target.hostname and not (target.username or target.password or target.fragment),
                    "Invalid returned reference URL")
            if self.live:
                require(target.scheme == "https" and target.port in {None, 443}, "Expected HTTPS reference URL")
            else:
                require(f"{target.scheme}://{target.netloc}" == self.destination and not target.query,
                        "Expected fixture reference URL")
            self.reserve(".upload-accepted", "upload_accepted")
            self.upload_url = uploaded
            if self.live:
                self.mirror.setdefault("uploads", {})["before-source"] = SOURCE_SHA256
            return response
        except Exception:
            response.close()
            raise RuntimeError("Supplier upload outcome requires local status review") from None

    async def generate(self, session, body):
        require(self.confirmation and self.price_count == 2 and self.marker.exists() and self.upload_url and not self.task,
                "Edit requires the one accepted reference upload")
        self.check_release(self.confirmation)
        require(isinstance(body, dict) and set(body) == {"size", "images", "prompt"}
                and body["size"] == SIZE and body["images"] == [self.upload_url],
                "Unexpected edit payload or source URL")
        prompt = body["prompt"]
        require(isinstance(prompt, str) and sha256(prompt.encode()).hexdigest() == self.scenario["prompt_sha256"]
                and not re.search(r"(?:https?://|data:image|\b[0-9a-f]{64}\b)", prompt, re.I),
                "Unexpected edit prompt")
        self.reserve(".generation", "generation_attempt")
        response = await self.media_post(session, GENERATE, json=body)
        try:
            require(response.status == 200, "Supplier edit HTTP status was not 200")
            result = await response.json(content_type=None)
            require(result.get("code") in (None, 200), "Supplier edit did not succeed")
            task = result["data"]["id"]
            require(isinstance(task, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", task), "Invalid supplier task id")
            self.reserve(".accepted", "generation_accepted", task=task)
            self.task = task
            if self.live:
                self.mirror["submits"].append((MODEL, {"size": SIZE, "images": ["supplier-upload-1"],
                                                       "prompt_sha256": self.scenario["prompt_sha256"]}))
            return response
        except Exception:
            response.close()
            raise RuntimeError("Supplier generation outcome requires local status review") from None

    async def request(self, session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        operation = (method.upper(), address.path)
        origin = f"{address.scheme}://{address.netloc}"
        if origin == self.destination:
            require(not (address.query or address.fragment or address.username or address.password)
                    or str(url) == self.output_url, "Unexpected supplier URL parameters")
            try:
                if operation == ("POST", UPLOAD):
                    require(not args and kwargs.get("json") is None, "Unexpected upload arguments")
                    return await self.upload(session, kwargs.get("data"))
                if operation == ("POST", GENERATE):
                    require(not args and kwargs.get("data") is None, "Unexpected edit arguments")
                    return await self.generate(session, kwargs.get("json"))
                if operation == ("POST", PRICE):
                    require(not self.initial_price_started and not self.confirmation and not self.marker.exists()
                            and kwargs.get("json") == {"model_id": MODEL, "input": QUOTE_TIER},
                            "Unexpected or duplicate initial price")
                    self.initial_price_started = True
            except (ValueError, FileExistsError):
                self.record("blocked", operation=operation[1])
                raise
        if self.output_url and str(url) == self.output_url:
            require(operation[0] == "GET" and not self.download_started, "Expected one supplier result download")
            self.download_started = True
        return await super().request(session, method, url, *args, **kwargs)
