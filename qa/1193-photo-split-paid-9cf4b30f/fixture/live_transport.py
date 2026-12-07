"""Native #46 WaveSpeed transport fence. Installing it makes no requests."""

from contextvars import ContextVar
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
from urllib.request import getproxies
from urllib.parse import urlsplit

import aiohttp
from PIL import Image

from ComfyArt.api import wavespeed

_ROLES = {"source": ("9:16", 0), "poster": ("3:4", 1)}
_LOCAL = {"127.0.0.1", "localhost", "::1"}
_PROVIDER = "api.wavespeed.ai"
_POLL = re.compile(r"/api/v3/predictions/([A-Za-z0-9_-]+)/result")
_TASK = re.compile(r"[A-Za-z0-9_-]+")
_MODEL = re.compile(r"[a-zA-Z0-9._-]+(?:/[a-zA-Z0-9._-]+)+")
_PRICE_FIELDS = {
    "aspect_ratio": re.compile(r"[0-9]+:[0-9]+"),
    "resolution": re.compile(r"[a-zA-Z0-9._-]+"),
    "quality": re.compile(r"[a-zA-Z0-9._-]+"),
    "output_format": re.compile(r"[a-zA-Z0-9._-]+"),
}
_DISALLOWED_MEDIA = (
    "ref", "refs", "base", "mask", "mask_image", "reference_image", "reference_images",
    "video", "audio", "reference_videos", "reference_audios", "first_frame", "last_frame", "last_image",
)


class TransportRefused(RuntimeError):
    """A request was blocked by the test transport."""


def _require(value, message):
    if not value:
        raise TransportRefused(message)


def _digest(data):
    return sha256(data).hexdigest()


def _body(kwargs):
    body = kwargs.get("json", kwargs.get("data"))
    if isinstance(body, (str, bytes)):
        try:
            body = json.loads(body)
        except ValueError:
            raise TransportRefused("Invalid generation JSON") from None
    _require(isinstance(body, dict), "The request must have an object body")
    return body


def _images(body):
    images = body.get("images")
    if images is None:
        images = []
    _require(isinstance(images, list), "The images field must be ordered URLs")
    if body.get("image"):
        _require(not images, "Ambiguous image fields")
        images = [body["image"]]
    _require(all(isinstance(url, str) and url for url in images), "Invalid image reference")
    return images


def _price_field(inputs, key):
    value = inputs.get(key)
    if value is not None:
        _require(isinstance(value, str) and _PRICE_FIELDS[key].fullmatch(value), "Invalid official price input")
        return value.lower()
    return None


def _result_data(payload):
    if not isinstance(payload, dict) or payload.get("code") not in (None, 200):
        return {}
    data = payload.get("data")
    return data if isinstance(data, dict) else {}


async def _json(response):
    try:
        return await response.json(content_type=None)
    except (ValueError, aiohttp.ClientError):
        return None


def _is_ok(response):
    return 200 <= response.status < 300


def _safe_cdn(url):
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
            and host not in {_PROVIDER, "api.deepseek.com"}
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
        raise TransportRefused(f"A prior {path.name} exists. Reconcile that attempt before repeating it.") from None


class LiveTransport:
    """Bind two still submissions to official quote rows and observed source bytes."""

    def __init__(self, monkeypatch, out, prompts, *, budget_usd=1.0):
        self.out = Path(out)
        self.out.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.prompts = dict(prompts) if isinstance(prompts, dict) else dict(zip(_ROLES, prompts, strict=True))
        _require(set(self.prompts) == set(_ROLES) and len(set(self.prompts.values())) == len(_ROLES)
                 and all(isinstance(x, str) and x for x in self.prompts.values()),
                 "Two exact stage prompts are required")
        _require(math.isfinite(budget_usd) and budget_usd > 0, "An explicit positive media ceiling is required")
        self.budget_usd = budget_usd
        self.submits, self.uploads, self.price_rows, self.events = [], [], [], []
        self.originals, self.tasks = {}, {}
        self._approved, self._uploaded, self._outputs = {}, {}, {}
        self._upload_bytes = ContextVar("photo_split_upload", default=None)
        self._request = aiohttp.ClientSession._request
        self._upload = wavespeed._upload
        self._download = wavespeed._download
        monkeypatch.setattr(aiohttp.ClientSession, "_request", lambda session, *a, **kw: self._guard(session, *a, **kw))
        monkeypatch.setattr(wavespeed, "_upload", self._upload_source)
        monkeypatch.setattr(wavespeed, "_download", self._download_result)

    def _record(self, event, **fields):
        row = {"event": event, **fields}
        self.events.append(row)
        with self.out.joinpath("wavespeed-events.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _latch(self, name, row):
        _write_once(self.out / name, (json.dumps(row, ensure_ascii=False, indent=2) + "\n").encode())

    def authorize(self, role, quote, *, source_sha256=None, start_confirmed=None):
        """Arm a native-approved row. When arming before Start, supply its persisted receipt callback."""
        _require(role in _ROLES and role not in self._approved, "Unexpected or already-authorized role")
        _require(start_confirmed is None or callable(start_confirmed), "Start proof must be callable")
        approval = quote if isinstance(quote, dict) else {"price_usd": quote}
        model = approval.get("model") or approval.get("routed_model")
        amount = approval.get("price_usd", approval.get("usd", approval.get("amount_usd")))
        _require(approval.get("price_source", "quote") == "quote" and approval.get("units", 1) == 1,
                 "One exact official price row is required")
        _require(type(amount) in (int, float) and math.isfinite(amount) and amount > 0,
                 "The application must confirm a positive exact USD quote")
        ratio, refs = _ROLES[role]
        matches = {
            (row["model"], row["quality"], row["output_format"])
            for row in self.price_rows
            if row["ratio"] == ratio and row["resolution"] == "2k" and row["refs"] == refs
            and row["http"] == 200 and row["price_usd"] is not None
            and abs(row["price_usd"] - amount) <= 1e-6 and (not model or row["model"] == model)
        }
        _require(len(matches) == 1, "No unique matching official model/price/tier/reference-count row")
        model, quality, output_format = matches.pop()
        _require(amount + sum(row["price_usd"] for row in self._approved.values()) <= self.budget_usd,
                 "Confirmed media rows exceed this case's authorized amount")
        if role == "source":
            _require(not self.tasks and source_sha256 is None, "The first source image must be reference-free")
        else:
            placed = self.originals.get("source", {}).get("placed_sha256")
            _require(placed and (source_sha256 is None or source_sha256 == placed),
                     "Poster approval requires the actual placed source bytes")
            source_sha256 = placed
        row = {"role": role, "model": model, "price_usd": amount, "ratio": ratio, "resolution": "2k",
               "refs": refs, "quality": quality, "output_format": output_format,
               "source_sha256": source_sha256, "prompt_sha256": _digest(self.prompts[role].encode())}
        self._latch(f"{role}-approval.json", row)
        self._approved[role] = {**row, "start_confirmed": start_confirmed}
        self._record("approved", **row)
        return row

    def _approval(self, role):
        row = self._approved.get(role)
        _require(row is not None and (row["start_confirmed"] is None or row["start_confirmed"]() is True),
                 "Provider call has no confirmed native Start for this role")
        return row

    async def _external(self, session, method, url, *args, **kwargs):
        kwargs["allow_redirects"] = False
        if proxy := getproxies().get("https"):
            kwargs["proxy"] = proxy
        try:
            return await self._request(session, method, url, *args, **kwargs)
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            self._record("transport_error", category=type(exc).__name__, method=method.upper())
            raise TransportRefused("An approved provider request had an uncertain transport outcome") from None

    async def _guard(self, session, method, url, *args, **kwargs):
        verb = method.upper()
        target = urlsplit(str(url))
        if target.hostname in _LOCAL and target.scheme == "http":
            return await self._request(session, method, url, *args, **kwargs)
        if verb == "GET" and str(url) in self._outputs:
            _require(not any(k.lower() in {"authorization", "cookie"} for k in session.headers)
                     and not kwargs.get("auth") and not kwargs.get("headers"),
                     "The admitted CDN fetch must use a credential-free session")
            response = await self._external(session, method, url, *args, **kwargs)
            if _is_ok(response):
                await self._archive_original(self._outputs[str(url)], response)
            return response
        _require(target.scheme == "https" and target.hostname == _PROVIDER and target.port in (None, 443)
                 and not target.username and not target.password and not target.query and not target.fragment,
                 "External destination is outside the authorized WaveSpeed API/CDN")
        path = target.path
        if verb == "GET" and path in ("/api/v3/models", "/api/v3/balance"):
            return await self._external(session, method, url, *args, **kwargs)
        if verb == "GET" and (match := _POLL.fullmatch(path)):
            task = match[1]
            role = next((role for role, accepted in self.tasks.items() if accepted == task), None)
            _require(role, "The result request must refer to an accepted task from this run")
            response = await self._external(session, method, url, *args, **kwargs)
            data = _result_data(await _json(response)) if _is_ok(response) else {}
            if data.get("status") == "completed":
                urls = data.get("outputs")
                _require(data.get("id") == task and isinstance(urls, list) and len(urls) == 1 and _safe_cdn(urls[0]),
                         "The completed task must return one attributable HTTPS image")
                _require(self._outputs.setdefault(urls[0], role) == role, "The output is already bound to another role")
            self._record("result", role=role, task_id=task, http=response.status,
                         completed=data.get("status") == "completed")
            return response
        if verb == "POST" and path == "/api/v3/model/price":
            body = _body(kwargs)
            model = body.get("model_id")
            inputs = body.get("input")
            _require(isinstance(model, str) and _MODEL.fullmatch(model) and isinstance(inputs, dict),
                     "The price request must carry an eligible model and singular input")
            row = {"model": model, "ratio": _price_field(inputs, "aspect_ratio"),
                   "resolution": _price_field(inputs, "resolution"), "refs": len(_images(inputs)),
                   "quality": _price_field(inputs, "quality"), "output_format": _price_field(inputs, "output_format")}
            response = await self._external(session, method, url, *args, **kwargs)
            price = wavespeed._official_price_amount(await _json(response)) if _is_ok(response) else None
            row.update(price_usd=price, http=response.status)
            self.price_rows.append(row)
            self._record("price", **row)
            return response
        if verb == "POST" and path == "/api/v3/media/upload/binary":
            row = self._approval("poster")
            sha = self._upload_bytes.get()
            _require(sha and sha == row["source_sha256"] and not self.uploads,
                     "Only the approved placed source may be uploaded once")
            self._latch("poster-upload-attempt.json", {"role": "poster", "source_sha256": sha})
            response = await self._external(session, method, url, *args, **kwargs)
            self._record("upload_response", role="poster", source_sha256=sha, http=response.status)
            return response

        _require(verb == "POST" and path.startswith("/api/v3/"), "Unapproved WaveSpeed operation")
        model = path.removeprefix("/api/v3/")
        body = _body(kwargs)
        role = next((role for role, prompt in self.prompts.items() if body.get("prompt") == prompt), None)
        _require(role, "The provider prompt differs from both frozen role prompts")
        approved = self._approval(role)
        _require(model == approved["model"] and body.get("aspect_ratio") == approved["ratio"]
                 and str(body.get("resolution") or "").lower() == approved["resolution"],
                 "The submit model or geometry differs from the confirmed official quote")
        _require(body.get("quality") == approved["quality"]
                 and (body.get("output_format") or "png") == (approved["output_format"] or "png")
                 and (body.get("output_format") or "png") in {"png", "jpeg", "webp"},
                 "An unapproved quality tier or non-still output reached the submit")
        _require(all(body.get(k, 1) == 1 for k in ("count", "n", "num_images"))
                 and not any(body.get(k) for k in _DISALLOWED_MEDIA),
                 "The stage must submit one static image with only its approved source")
        refs = _images(body)
        expected = [approved["source_sha256"]] if role == "poster" else []
        _require([self._uploaded.get(ref) for ref in refs] == expected,
                 "The supplier reference does not match the approved source bytes")
        receipt = {key: value for key, value in approved.items() if key != "start_confirmed"}
        self._latch(f"{role}-attempt.json", receipt)
        self.submits.append(receipt)
        response = await self._external(session, method, url, *args, **kwargs)
        data = _result_data(await _json(response)) if _is_ok(response) else {}
        task = data.get("id")
        receipt["http"] = response.status
        if isinstance(task, str) and _TASK.fullmatch(task) and task not in self.tasks.values():
            self.tasks[role] = task
            receipt["task_id"] = task
            self._latch(f"{role}-task.json", receipt)
        self._record("submit", **receipt)
        return response

    async def _upload_source(self, session, path, data=None, name=None):
        raw = data if data is not None else Path(path).read_bytes()
        digest = _digest(raw)
        approved = self._approval("poster")
        _require(digest == approved["source_sha256"] and not self.uploads,
                 "Only the actual placed source can be uploaded")
        token = self._upload_bytes.set(digest)
        try:
            url = await self._upload(session, path, raw, name)
        finally:
            self._upload_bytes.reset(token)
        _require(isinstance(url, str) and bool(url), "The provider upload returned no URL")
        self._uploaded[url] = digest
        row = {"role": "poster", "sha256": digest, "bytes": len(raw)}
        self.uploads.append(row)
        self._record("source_upload", **row)
        return url

    async def _download_result(self, _session, task, index, url):
        role = self._outputs.get(url)
        _require(role and index == 0 and self.tasks.get(role) == task,
                 "The download is not the first image from the admitted completed task")
        async with aiohttp.ClientSession(trust_env=True) as cdn:
            ref = await self._download(cdn, task, index, url)
        import folder_paths

        placed = Path(folder_paths.get_output_directory()) / ref["subfolder"] / ref["filename"]
        self.originals[role]["placed_sha256"] = _digest(placed.read_bytes())
        return ref

    async def _archive_original(self, role, response):
        # aiohttp caches read() bytes for the production downloader's read of this same response.
        raw = await response.read()
        _require(0 < len(raw) <= 16 * 1024 * 1024, "Provider image exceeds this fixture's download bounds")
        try:
            with Image.open(BytesIO(raw)) as image:
                format_ = image.format
                _require(format_ in {"PNG", "JPEG", "WEBP"} and getattr(image, "n_frames", 1) == 1,
                         "The CDN response was not a single static image")
                pixels = list(image.size)
                image.verify()
        except (OSError, ValueError):
            raise TransportRefused("The admitted CDN response was not a readable still image") from None
        ext = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[format_]
        filename = f"{role}-original.{ext}"
        item = {"file": filename, "sha256": _digest(raw), "bytes": len(raw), "format": format_, "pixels": pixels}
        existing = self.originals.get(role)
        if existing is None:
            _write_once(self.out / filename, raw)
            self.originals[role] = item
            self._record("original", role=role, **item)
        else:
            _require(existing["sha256"] == item["sha256"], "Provider bytes changed for the accepted task")
