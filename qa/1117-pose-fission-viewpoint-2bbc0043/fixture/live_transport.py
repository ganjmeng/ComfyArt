"""A manifest-scoped WaveSpeed fence for the #35 native acceptance fixture."""

from contextvars import ContextVar
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import getproxies

import aiohttp
from PIL import Image

from ComfyArt.api import wavespeed

MODEL = "google/nano-banana-pro/edit"
RATIO = "3:4"
RESOLUTION = "2k"

_PROVIDER = "api.wavespeed.ai"
_LOCAL = {"127.0.0.1", "localhost", "::1"}
_TASK = re.compile(r"[A-Za-z0-9_-]+")
_POLL = re.compile(r"/api/v3/predictions/([A-Za-z0-9_-]+)/result")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_FORMATS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}
_SUBMIT_FIELDS = {
    "prompt", "images", "aspect_ratio", "resolution", "output_format",
    "enable_base64_output", "enable_sync_mode",
}
_PRICE_FIELDS = {"aspect_ratio", "resolution", "images", "output_format"}


class TransportRefused(RuntimeError):
    """The fixture blocked an unapproved or unverified request."""


def _require(condition, message):
    if not condition:
        raise TransportRefused(message)


def _digest(data):
    return sha256(data).hexdigest()


def _safe_url(url):
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        return (
            parsed.scheme == "https" and parsed.port in (None, 443)
            and not parsed.username and not parsed.password and not parsed.fragment
            and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}", host)
            and not host.endswith((".local", ".test", ".localhost", ".internal"))
        )
    except ValueError:
        return False


def _write_once(path, data):
    try:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
    except FileExistsError:
        raise TransportRefused(f"{path.name} already exists. Reconcile that attempt before repeating it.") from None


def _body(kwargs):
    body = kwargs.get("json", kwargs.get("data"))
    if isinstance(body, (str, bytes)):
        try:
            body = json.loads(body)
        except ValueError:
            raise TransportRefused("Invalid request JSON") from None
    _require(isinstance(body, dict), "Expected an object request body")
    return body


async def _json(response):
    try:
        return await response.json(content_type=None)
    except (ValueError, aiohttp.ClientError):
        return None


def _result_data(payload):
    if not isinstance(payload, dict) or payload.get("code") not in (None, 200):
        return {}
    data = payload.get("data")
    return data if isinstance(data, dict) else {}


def _ok(response):
    return 200 <= response.status < 300


def _format(inputs):
    result = inputs.get("output_format") or "png"
    _require(result in ("png", "jpeg"), "The shot must use an approved still output format")
    return result


class LiveTransport:
    """Bind one native approval to the requested Nano Banana Pro shot slots."""

    def __init__(self, monkeypatch, out, *, budget_usd=None, expected_slots=None):
        _require(budget_usd is None or (type(budget_usd) in (int, float)
                 and math.isfinite(budget_usd) and budget_usd > 0), "Invalid total media ceiling")
        self.expected_slots = tuple(expected_slots) if expected_slots is not None else None
        if self.expected_slots is not None:
            _require(all(type(slot) in (int, str) and slot != "" for slot in self.expected_slots)
                     and 1 <= len(self.expected_slots) == len(set(self.expected_slots)) <= 4,
                     "The manifest must give one to four unique shot slots")
        self.shot_count = len(self.expected_slots) if self.expected_slots is not None else 4
        self.out = Path(out)
        self.out.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.budget_usd = budget_usd
        self.submits, self.uploads, self.price_rows, self.events = [], [], [], []
        self.originals, self.tasks = {}, {}
        self._approved, self._uploaded, self._outputs = {}, {}, {}
        self._source_sha256, self._start_confirmed = "", None
        self._upload_attempts = 0
        self._upload_context = ContextVar("pose_fission_upload", default=None)
        self._request = aiohttp.ClientSession._request
        self._upload = wavespeed._upload
        self._download = wavespeed._download
        monkeypatch.setattr(aiohttp.ClientSession, "_request",
                            lambda session, *args, **kwargs: self._guard(session, *args, **kwargs))
        monkeypatch.setattr(wavespeed, "_upload", self._upload_source)
        monkeypatch.setattr(wavespeed, "_download", self._download_result)

    def _record(self, event, **fields):
        row = {"event": event, **fields}
        self.events.append(row)
        with self.out.joinpath("wavespeed-events.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _latch(self, name, row):
        _write_once(self.out / name, (json.dumps(row, ensure_ascii=False, indent=2) + "\n").encode())

    def authorize(self, quote, source_sha256, start_confirmed):
        """Arm the frozen rows just before the browser posts Start."""
        _require(not self._approved and isinstance(quote, (list, tuple)) and len(quote) == self.shot_count,
                 "One native quote with exactly the manifest's row count is required")
        _require(isinstance(source_sha256, str) and _SHA256.fullmatch(source_sha256)
                 and callable(start_confirmed), "Provide the original SHA and native Start receipt callback")
        slots, approved = set(), {}
        for index, item in enumerate(quote, start=1):
            _require(isinstance(item, dict), "Invalid confirmed quote row")
            slot, prompt, model = item.get("slot"), item.get("prompt"), item.get("model")
            amount = item.get("price_usd", item.get("price"))
            _require(type(slot) in (int, str) and slot != "" and slot not in slots,
                     "Distinct shot slots are required")
            _require(self.expected_slots is None or slot == self.expected_slots[index - 1],
                     "The quote contains a slot outside the frozen manifest")
            _require(isinstance(prompt, str) and prompt.strip() and prompt not in approved,
                     "Distinct frozen prompts are required")
            _require(model == MODEL and item.get("price_source", "quote") == "quote"
                     and not item.get("unpriced") and type(item.get("units", 1)) is int
                     and item.get("units", 1) == 1 and item.get("ratio", RATIO) == RATIO
                     and item.get("resolution", RESOLUTION) == RESOLUTION,
                     "Every approved row must match one Nano Banana Pro 3:4 2K edit")
            _require(type(amount) in (int, float) and math.isfinite(amount) and amount > 0,
                     "Every approved row requires a positive official USD quote")
            formats = {row["output_format"] for row in self.price_rows
                       if row["http"] == 200 and row["price_usd"] is not None
                       and abs(row["price_usd"] - amount) <= 1e-6}
            if item.get("output_format"):
                formats.intersection_update([_format(item)])
            _require(len(formats) == 1, "No unique official tier and format price matches this row")
            approved[prompt] = {
                "slot": slot, "ordinal": index, "model": MODEL, "ratio": RATIO, "resolution": RESOLUTION,
                "price_usd": amount, "output_format": formats.pop(), "refs": 1,
                "source_sha256": source_sha256, "prompt_sha256": _digest(prompt.encode()),
            }
            slots.add(slot)
        rows = list(approved.values())
        total = math.fsum(row["price_usd"] for row in rows)
        _require(self.budget_usd is None or total <= self.budget_usd + 1e-6,
                 "The confirmed rows exceed the authorized media ceiling")
        self._latch("pose-fission-approval.json", {"price_usd": total, "rows": rows})
        self._approved, self._source_sha256, self._start_confirmed = approved, source_sha256, start_confirmed
        self._record("approved", price_usd=total, rows=len(rows))
        return rows

    def _require_start(self):
        _require(self._start_confirmed is not None and self._start_confirmed() is True,
                 "The browser has not recorded this group's Start")

    async def _external(self, session, method, url, *args, **kwargs):
        kwargs["allow_redirects"] = False
        if proxy := getproxies().get("https"):
            kwargs["proxy"] = proxy
        try:
            return await self._request(session, method, url, *args, **kwargs)
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            self._record("transport_error", category=type(exc).__name__, method=method.upper())
            raise TransportRefused("A permitted request had an uncertain transport outcome") from None

    async def _guard(self, session, method, url, *args, **kwargs):
        verb, public_url = method.upper(), str(url)
        target = urlsplit(public_url)
        if target.hostname in _LOCAL and target.scheme == "http":
            return await self._request(session, method, url, *args, **kwargs)
        if verb == "GET" and public_url in self._outputs:
            _require(not any(name.lower() in {"authorization", "cookie"} for name in session.headers)
                     and not kwargs.get("auth") and not kwargs.get("headers"),
                     "The admitted CDN fetch requires a credential-free session")
            response = await self._external(session, method, url, *args, **kwargs)
            if _ok(response):
                await self._archive_original(self._outputs[public_url], response)
            return response
        _require(target.hostname == _PROVIDER and _safe_url(public_url) and not target.query,
                 "Destination is outside the permitted WaveSpeed API/CDN")
        path = target.path
        if verb == "GET" and path in ("/api/v3/models", "/api/v3/balance"):
            return await self._external(session, method, url, *args, **kwargs)
        if verb == "GET" and (poll := _POLL.fullmatch(path)):
            slot = next((slot for slot, task in self.tasks.items() if task == poll[1]), None)
            _require(slot is not None, "The result request does not belong to an accepted shot")
            response = await self._external(session, method, url, *args, **kwargs)
            data = _result_data(await _json(response)) if _ok(response) else {}
            if data.get("status") == "completed":
                urls = data.get("outputs")
                _require(data.get("id") == poll[1] and isinstance(urls, list) and len(urls) == 1
                         and _safe_url(urls[0]) and urlsplit(urls[0]).hostname != _PROVIDER,
                         "The accepted shot must return one independently attributable HTTPS image")
                _require(self._outputs.setdefault(urls[0], slot) == slot,
                         "The CDN output is already bound to another shot")
            self._record("result", slot=slot, task_id=poll[1], http=response.status,
                         completed=data.get("status") == "completed")
            return response
        _require(verb == "POST", "Unapproved WaveSpeed operation")
        if path == "/api/v3/model/price":
            return await self._price(session, method, url, *args, **kwargs)
        if path == "/api/v3/media/upload/binary":
            return await self._upload_request(session, method, url, *args, **kwargs)
        _require(path == f"/api/v3/{MODEL}", "The submission does not use the confirmed edit model")
        return await self._submit(session, method, url, *args, **kwargs)

    async def _price(self, session, method, url, *args, **kwargs):
        body = _body(kwargs)
        inputs = body.get("input")
        _require(body.get("model_id") == MODEL and isinstance(inputs, dict)
                 and inputs.get("aspect_ratio") == RATIO and inputs.get("resolution") == RESOLUTION
                 and inputs.get("images") == ["ref-1"] and set(inputs).issubset(_PRICE_FIELDS),
                 "The official price request must match 3:4 2K and one placeholder input")
        output_format = _format(inputs)
        response = await self._external(session, method, url, *args, **kwargs)
        amount = wavespeed._official_price_amount(await _json(response)) if _ok(response) else None
        row = {"model": MODEL, "ratio": RATIO, "resolution": RESOLUTION, "refs": 1,
               "output_format": output_format, "price_usd": amount, "http": response.status}
        self.price_rows.append(row)
        self._record("price", **row)
        return response

    async def _upload_request(self, session, method, url, *args, **kwargs):
        self._require_start()
        form = kwargs.get("data")
        fields = form._fields if isinstance(form, aiohttp.FormData) else []
        _require(len(fields) == 1 and fields[0][0].get("name") == "file"
                 and isinstance(fields[0][2], bytes), "Expected a single multipart source image")
        raw = fields[0][2]
        source_sha256 = _digest(raw)
        _require(self._upload_context.get() == source_sha256 == self._source_sha256
                 and self._upload_attempts < self.shot_count,
                 f"The native upload must use the frozen source, at most {self.shot_count} times")
        self._upload_attempts += 1
        row = {"ordinal": self._upload_attempts, "sha256": source_sha256, "bytes": len(raw)}
        self._latch(f"source-upload-{self._upload_attempts}-attempt.json", row)
        response = await self._external(session, method, url, *args, **kwargs)
        data = _result_data(await _json(response)) if _ok(response) else {}
        download_url = data.get("download_url")
        self._record("upload_response", **row, http=response.status)
        if _ok(response):
            _require(_safe_url(download_url), "WaveSpeed did not return a secure source URL")
            self._uploaded[download_url] = source_sha256
            self.uploads.append(row)
        return response

    async def _upload_source(self, session, path, data=None, name=None):
        self._require_start()
        raw = data if data is not None else Path(path).read_bytes()
        digest = _digest(raw)
        _require(digest == self._source_sha256, "The source file differs from the frozen bytes")
        token = self._upload_context.set(digest)
        try:
            url = await self._upload(session, path, data, name)
        finally:
            self._upload_context.reset(token)
        _require(isinstance(url, str) and self._uploaded.get(url) == digest,
                 "The source upload cache points outside this test run")
        return url

    async def _submit(self, session, method, url, *args, **kwargs):
        self._require_start()
        body = _body(kwargs)
        prompt = body.get("prompt")
        approved = self._approved.get(prompt) if isinstance(prompt, str) else None
        _require(approved and set(body).issubset(_SUBMIT_FIELDS)
                 and body.get("aspect_ratio") == RATIO and body.get("resolution") == RESOLUTION
                 and _format(body) == approved["output_format"] and not body.get("enable_sync_mode")
                 and not body.get("enable_base64_output"), "The submit differs from the confirmed static shot")
        latest = next((row for row in reversed(self.price_rows)
                       if row["output_format"] == approved["output_format"]), None)
        _require(latest and latest["http"] == 200 and latest["price_usd"] is not None
                 and abs(latest["price_usd"] - approved["price_usd"]) <= 1e-6,
                 "The official price changed after this shot was approved")
        images = body.get("images")
        _require(isinstance(images, list) and len(images) == 1 and isinstance(images[0], str)
                 and self._uploaded.get(images[0]) == self._source_sha256,
                 "Each approved shot must use the same single uploaded original")
        receipt = dict(approved)
        ordinal, slot = receipt["ordinal"], receipt["slot"]
        self._latch(f"shot-{ordinal}-attempt.json", receipt)
        self.submits.append(receipt)
        response = await self._external(session, method, url, *args, **kwargs)
        receipt["http"] = response.status
        task = _result_data(await _json(response)).get("id") if _ok(response) else None
        if isinstance(task, str) and _TASK.fullmatch(task) and task not in self.tasks.values():
            self._latch(f"shot-{ordinal}-task.json", {**receipt, "task_id": task})
            receipt["task_id"] = task
            self.tasks[slot] = task
        self._record("submit", **receipt)
        return response

    async def _download_result(self, _session, task, index, url):
        slot = self._outputs.get(url)
        _require(slot is not None and index == 0 and self.tasks.get(slot) == task,
                 "The download must be the accepted shot's first image")
        async with aiohttp.ClientSession(trust_env=True) as cdn:
            ref = await self._download(cdn, task, index, url)
        import folder_paths

        placed = Path(folder_paths.get_output_directory()) / ref["subfolder"] / ref["filename"]
        self.originals[slot]["placed_sha256"] = _digest(placed.read_bytes())
        return ref

    async def _archive_original(self, slot, response):
        limit = 16 * 1024 * 1024
        _require(response.content_length is None or 0 < response.content_length <= limit,
                 "Provider still is outside the fixture's image size bound")
        raw = await response.read()
        _require(0 < len(raw) <= limit, "Provider still is outside the fixture's image size bound")
        try:
            with Image.open(BytesIO(raw)) as image:
                format_, pixels = image.format, list(image.size)
                _require(format_ in _FORMATS and getattr(image, "n_frames", 1) == 1,
                         "The CDN response must be a single static image")
                image.verify()
        except (OSError, ValueError):
            raise TransportRefused("The CDN response was not a readable still") from None
        digest = _digest(raw)
        existing = self.originals.get(slot)
        if existing is not None:
            _require(existing["sha256"] == digest, "The accepted shot's image bytes changed")
            return
        ordinal = next(row["ordinal"] for row in self._approved.values() if row["slot"] == slot)
        name = f"shot-{ordinal}-original.{_FORMATS[format_]}"
        _write_once(self.out / name, raw)
        record = {"file": name, "sha256": digest, "bytes": len(raw), "format": format_, "pixels": pixels}
        self.originals[slot] = record
        self._record("original", slot=slot, **record)

    def verify_placed(self, slot, raw):
        """Verify the independently loaded canvas bytes without another image copy."""
        record = self.originals.get(slot)
        digest = _digest(raw)
        _require(record and digest == record.get("placed_sha256"),
                 "The browser's image does not match this task's saved delivery")
        record["canvas_sha256"] = digest
        self._record("canvas", slot=slot, sha256=digest, matches_original=digest == record["sha256"])
        return digest
