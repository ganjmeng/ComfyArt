"""Loopback-only transport for one native Start covering three no-reference stills."""

import asyncio
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import aiohttp
from PIL import Image


PRICE = "/api/v3/model/price"
READS = {"/api/v3/models", "/api/v3/balance"}
NO_REFERENCE = ("refs", "ref_modes", "base", "image", "images", "reference_images", "params")
GIT_ID = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
TASK_ID = re.compile(r"[A-Za-z0-9_-]+")


class ThreeBoardFence:
    def __init__(self, out, *, pins, rows, expected_model, expected_inputs, native_blocks,
                 supplier_origin, expected_unit_usd, attempt_dir=None):
        self.out = Path(out)
        self.pins = dict(pins)
        assert set(self.pins) == {"head", "tree", "dist"} and all(GIT_ID.fullmatch(x) for x in self.pins.values())
        self.rows = tuple((row["role"], row["prompt_sha256"]) for row in rows)
        assert len(self.rows) == len({role for role, _ in self.rows}) == len({digest for _, digest in self.rows}) == 3
        assert all(role and DIGEST.fullmatch(digest) for role, digest in self.rows)
        assert re.fullmatch(r"[a-z0-9_.-]+/[a-z0-9_.-]+/text-to-image", expected_model)
        assert set(expected_inputs) == {"resolution", "aspect_ratio"} and all(expected_inputs.values())
        self.origin = self._supplier_origin(supplier_origin)
        self.model = expected_model
        self.tier = dict(expected_inputs)
        self.unit_usd = Decimal(str(expected_unit_usd))
        assert self.unit_usd.is_finite() and self.unit_usd > 0
        self.total_usd = self.unit_usd * 3
        self.native_blocks = native_blocks
        self.markers = self.out / "attempts" if attempt_dir is None else Path(attempt_dir)
        self.markers.mkdir(mode=0o700, exist_ok=attempt_dir is not None)
        assert not any(self.markers.glob("board-*.json")), "A prior supplier attempt is already latched"
        self.ask = None
        self.prices, self.submits, self.events, self.blocked = [], [], [], []
        self.tasks, self.originals, self._cdn = {}, {}, {}
        self._lock = asyncio.Lock()

    @staticmethod
    def _supplier_origin(value):
        origin = value.rstrip("/")
        address = urlsplit(origin)
        assert address.scheme == "http" and address.hostname == "127.0.0.1" and address.port
        assert origin == f"http://127.0.0.1:{address.port}"
        return origin

    def install(self, monkeypatch, wavespeed):
        """Replace only WaveSpeed's HTTP boundary. Other app HTTP sessions stay on the runner's local stubs."""
        assert not hasattr(self, "_price_amount")
        assert wavespeed._base().rstrip("/") == self.origin
        self._price_amount = wavespeed._official_price_amount
        monkeypatch.setattr(wavespeed, "aiohttp", self)

    def __getattr__(self, name):
        return getattr(aiohttp, name)

    def ClientSession(self, *args, **kwargs):
        session = aiohttp.ClientSession(*args, **kwargs)
        delegate = session._request

        async def request(method, url, *request_args, **request_kwargs):
            return await self._request(delegate, session.headers, method, url, *request_args, **request_kwargs)

        session._request = request
        return session

    def _record(self, event, **fields):
        row = {"event": event, **fields}
        self.events.append(row)
        with (self.out / "supplier-ledger.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _assert_started(self):
        started = [row for row in self.native_blocks() if row.get("kind") == "plan_quote"
                   and row.get("status") == "answered" and row.get("selected") == ["start"]]
        assert self.ask is not None and len(started) == 1 and started[0].get("ask_id") == self.ask, (
            "No single matching native Start")

    def arm(self, pending, steps, quote, opening_balance):
        """Bind one exact, still-pending native card before the browser can click Start."""
        assert self.ask is None and self.counts() == [1, 0, 0]
        assert pending.get("kind") == "plan_quote" and pending.get("status") == "pending"
        assert pending["price_state"] == "quote" and len(pending["lines"]) == len(steps) == len(quote.lines) == 3
        assert quote.ask and Decimal(str(quote.total)) == self.total_usd
        assert Decimal(str(opening_balance)) >= self.total_usd
        for (role, digest), card, step, line in zip(self.rows, pending["lines"], steps, quote.lines, strict=True):
            args = step["arguments"]
            assert step["tool"] == "generate_image" and step["text"] == role and role in card["text"]
            assert args.get("model") == self.model, "This comparison needs the pinned explicit tool model"
            assert line.source == card["source"] == "quote" and line.routed_model == self.model
            assert line.units == 1 and Decimal(str(line.amount)) == self.unit_usd
            assert type(args.get("count")) is int and args["count"] == 1 and args["ratio"] == self.tier["aspect_ratio"]
            assert not any(args.get(key) for key in NO_REFERENCE), "The quote must be reference-free"
            assert sha256(args["prompt"].encode()).hexdigest() == digest, "An armed prompt is not frozen"
        self.ask = pending["ask_id"]
        assert isinstance(self.ask, str) and self.ask
        self._record("native_quote_armed", pins=self.pins, model=self.model, tier=self.tier,
                     unit_usd=str(self.unit_usd), total_usd=str(self.total_usd), prompts=[digest for _, digest in self.rows])

    def counts(self):
        return [len(self.prices), len(self.submits), 0]

    def finish(self):
        self._assert_started()
        assert self.counts() == [4, 3, 0] and len(self.tasks) == len(self.originals) == 3
        assert {role for role, _ in self.rows} == self.tasks.keys() == self.originals.keys()
        assert len({row["sha256"] for row in self.originals.values()}) == 3
        assert len(list(self.markers.glob("board-*.json"))) == 3
        return {"pins": self.pins, "counts": self.counts(), "native_starts": 1,
                "distinct_prestart_price_requests": 1, "quote_rows": 3, "total_test_usd": str(self.total_usd),
                "new_supplier_fees_usd": 0, "originals": self.originals}

    def _assert_origin(self, url):
        address = urlsplit(str(url))
        assert f"{address.scheme}://{address.netloc}" == self.origin and not address.username and not address.fragment, (
            "WaveSpeed fixture only allows its pinned loopback origin")
        return address

    def _prepare_http(self, headers, kwargs, *, cdn):
        assert not kwargs.get("proxy"), "The synthetic provider must never use a proxy"
        kwargs["allow_redirects"] = False

    def _validate_result_url(self, output):
        address = self._assert_origin(output)
        assert address.path.startswith("/cdn/"), "Only a task's local CDN result can be fetched"

    async def _request(self, delegate, headers, method, url, *args, **kwargs):
        verb = method.upper()
        if str(url) in self._cdn:
            role = self._cdn[str(url)]
            assert verb == "GET" and role not in self.originals
            self._prepare_http(headers, kwargs, cdn=True)
            try:
                response = await delegate(method, url, *args, **kwargs)
                if not response.ok:
                    raise AssertionError(f"Task result returned HTTP {response.status}")
                raw = await response.read()
            except (aiohttp.ClientError, asyncio.TimeoutError):
                raise AssertionError("Unable to read the registered task result bytes") from None
            with Image.open(BytesIO(raw)) as media:
                suffix = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[media.format]
                pixels = list(media.size)
            index = self._row_number(role)
            name = f"board-{index:02}.{suffix}"
            with (self.out / name).open("xb") as stream:
                stream.write(raw)
            metadata = {"file": name, "pixels": pixels, "sha256": sha256(raw).hexdigest(), "bytes": len(raw)}
            self.originals[role] = metadata
            self._record("original", row=index, task=self.tasks[role], **metadata)
            return response
        address = self._assert_origin(url)
        path = address.path
        assert not address.query
        self._prepare_http(headers, kwargs, cdn=False)
        if verb == "GET" and path in READS:
            return await delegate(method, url, *args, **kwargs)
        if verb == "POST" and path in {PRICE, f"/api/v3/{self.model}"}:
            body = kwargs.get("json") if kwargs.get("json") is not None else json.loads(kwargs["data"])
            async with self._lock:
                if path == PRICE:
                    return await self._price(body, delegate, method, url, args, kwargs)
                return await self._submit(body, delegate, method, url, args, kwargs)
        if verb == "GET":
            for role, task in self.tasks.items():
                if path == f"/api/v3/predictions/{task}/result":
                    response = await delegate(method, url, *args, **kwargs)
                    if response.ok:
                        result = (await response.json(content_type=None))["data"]
                        assert result["id"] == task
                        if result["status"] == "completed":
                            [output] = result["outputs"]
                            self._validate_result_url(output)
                            assert self._cdn.setdefault(output, role) == role
                    return response
        self.blocked.append({"method": verb, "upload": path.startswith("/api/v3/media/")})
        raise AssertionError("Unapproved synthetic supplier operation")

    async def _price(self, body, delegate, method, url, args, kwargs):
        if body != {"model_id": self.model, "input": self.tier}:
            self._record("quote_mismatch_blocked", model=body.get("model_id"),
                         input_fields=sorted((body.get("input") or {}).keys()))
            raise AssertionError("The quote's model or tier changed")
        before_start = not self.prices
        if before_start:
            assert self.ask is None and not self.submits
        else:
            self._assert_started()
            assert len(self.submits) < 3 and len(self.prices) == len(self.submits) + 1
        response = await delegate(method, url, *args, **kwargs)
        response.raise_for_status()
        amount = self._price_amount(await response.json(content_type=None))
        assert amount is not None and Decimal(str(amount)) == self.unit_usd
        self.prices.append(str(self.unit_usd))
        self._record("price", prestart=before_start, usd=str(self.unit_usd))
        return response

    def _row_number(self, role):
        return next(i for i, (label, _) in enumerate(self.rows, 1) if label == role)

    def _attempt_binding(self):
        return {}

    async def _submit(self, body, delegate, method, url, args, kwargs):
        self._assert_started()
        index = len(self.submits)
        assert index < len(self.rows) and len(self.prices) == index + 2
        role, digest = self.rows[index]
        assert {key: value for key, value in body.items() if key != "prompt"} == self.tier
        assert sha256(body["prompt"].encode()).hexdigest() == digest, "A submitted prompt is not frozen"
        row = {"row": index + 1, "prompt_sha256": digest, "source_count": 0}
        with (self.markers / f"board-{index + 1:02}.json").open("x", encoding="utf-8") as stream:
            json.dump({**row, **self._attempt_binding()}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        directory = os.open(self.markers, os.O_DIRECTORY | os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        self.submits.append(row)
        self._record("submission_attempt", **row)
        response = await delegate(method, url, *args, **kwargs)
        response.raise_for_status()
        task = (await response.json(content_type=None))["data"]["id"]
        assert TASK_ID.fullmatch(task) and task not in self.tasks.values()
        self.tasks[role] = task
        self._record("submission_accepted", row=index + 1, task=task)
        return response
