"""One explicitly released no-reference native batch, with auditable supplier bytes."""

import asyncio
from decimal import Decimal
from hashlib import sha256
import ipaddress
import json
import os
from pathlib import Path
from time import time
from urllib.parse import urlsplit

from three_board_transport import ThreeBoardFence


ORIGIN = "https://api.wavespeed.ai"
BALANCE = "/api/v3/balance"


def _publish_json(path, value):
    encoded = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
    tmp = path.with_suffix(".tmp")
    with tmp.open("xb") as stream:
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    os.link(tmp, path)
    tmp.unlink()
    descriptor = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return encoded


class ReleasedThreeBoardFence(ThreeBoardFence):
    def __init__(self, out, *, frozen, native_blocks, supplier_origin, attempt_dir,
                 official_receipt, official_sha256, max_age_s=3600, live=False):
        self.live = live
        assert not live or os.environ.get("YEBAI_RUN_LIVE") == "yes"
        receipt_path = Path(official_receipt)
        receipt_bytes = receipt_path.read_bytes()
        assert sha256(receipt_bytes).hexdigest() == official_sha256, "The canceled official receipt changed"
        assert 0 <= time() - receipt_path.stat().st_mtime <= max_age_s, "The pinned official quote is stale"
        receipt = json.loads(receipt_bytes)
        assert not (live and receipt.get("synthetic_fixture")), "A mock quote cannot authorize live submission"
        self.variant_sha = frozen["variant_sha256"]
        self.prompt_set_sha = sha256(("\n".join(row["prompt_sha256"] for row in frozen["rows"]) + "\n").encode()).hexdigest()
        assert receipt.get("corrected_plan_sha256") == self.variant_sha, "The official quote belongs to another prompt plan"
        assert receipt["verified"] and receipt["official_price"] and receipt["stopped_at"] == "native_quote_cancelled"
        assert receipt["pins"] == [frozen["pins"][key] for key in ("head", "tree", "dist")]
        assert receipt["price_attempts"] == receipt["effects"]["confirmation_cards"] == 1
        assert receipt["cancel"]["status"] == 202 and receipt["cancel"]["body"]["selected"] == ["cancel"]
        assert not (receipt["starts"] or receipt["supplier_blocked"] or receipt["browser_job_blocks"])
        assert not any(receipt["effects"][key] for key in ("uploads", "supplier_submits", "generation_commands"))
        assert receipt["canvas_images"] == 0 and Decimal(str(receipt["wallet_delta_usd"])) == 0
        assert receipt["prompt_sha256"] == [row["prompt_sha256"] for row in frozen["rows"]]
        [tier] = receipt["supplier_prices"]
        assert tier["http"] == 200 and tier["model"] == frozen["model"] and tier["parameters"] == frozen["tier"]
        unit = Decimal(tier["amount_usd"])
        assert unit == Decimal(receipt["quote_unit_usd"]) and unit * 3 == Decimal(receipt["quote_total_usd"])
        super().__init__(out, pins=frozen["pins"], rows=frozen["rows"], expected_model=frozen["model"],
                         expected_inputs=frozen["tier"], native_blocks=native_blocks, supplier_origin=supplier_origin,
                         expected_unit_usd=unit, attempt_dir=attempt_dir)
        self.quote_sha = official_sha256
        self.release_sha = None
        self.opening = None
        self._key = None

    def _supplier_origin(self, value):
        if not self.live:
            return super()._supplier_origin(value)
        assert value.rstrip("/") == ORIGIN
        return ORIGIN

    def install(self, monkeypatch, wavespeed):
        if self.live:
            from quote_transport import credential

            self._key = credential()
        super().install(monkeypatch, wavespeed)
        original_download = wavespeed._download

        async def download(_session, task, index, url):
            role = self._cdn.get(str(url))
            assert role is not None and task == self.tasks.get(role) and index == 0
            async with self.ClientSession(trust_env=False) as clean:
                return await original_download(clean, task, index, url)

        monkeypatch.setattr(wavespeed, "_download", download)

    def _prepare_http(self, headers, kwargs, *, cdn):
        if cdn:
            # The app's supplier session must not carry account authorization to an image URL.
            credential_names = {"authorization", "proxy-authorization", "cookie"}
            assert not any(key.lower() in credential_names for key in headers)
            assert not any(key.lower() in credential_names for key in (kwargs.get("headers") or {}))
            assert not kwargs.get("auth") and not kwargs.get("cookies")
        if not self.live:
            return super()._prepare_http(headers, kwargs, cdn=cdn)
        kwargs["proxy"] = os.environ.get("HTTPS_PROXY") or None
        kwargs["allow_redirects"] = False
        if not cdn:
            assert self._key
            kwargs["headers"] = {**(kwargs.get("headers") or {}), "Authorization": f"Bearer {self._key}"}

    def _validate_result_url(self, output):
        if not self.live:
            return super()._validate_result_url(output)
        address = urlsplit(output)
        assert address.scheme == "https" and address.hostname and address.port in (None, 443)
        assert not (address.username or address.password or address.fragment)
        host = address.hostname.rstrip(".")
        assert "." in host and not host.endswith((".localhost", ".local", ".internal"))
        try:
            numeric_host = ipaddress.ip_address(host)
        except ValueError:
            return
        assert numeric_host.is_global, "A provider CDN URL cannot point to a private address"

    def _assert_started(self):
        assert self.release_sha is not None, "The paid native card is not independently released"
        super()._assert_started()

    def _attempt_binding(self):
        return {"release_sha256": self.release_sha, "head": self.pins["head"],
                "corrected_plan_sha256": self.variant_sha, "prompt_set_sha256": self.prompt_set_sha,
                "canceled_official_receipt_sha256": self.quote_sha}

    async def balance(self):
        async with self.ClientSession(trust_env=False) as session:
            async with session.get(self.origin + BALANCE) as response:
                response.raise_for_status()
                amount = Decimal(str((await response.json())["data"]["balance"]))
                assert amount.is_finite() and amount >= 0
                return amount

    async def authorize_release(self, pending, steps, priced_quote, *, timeout=220):
        assert self.opening is None
        self.opening = await self.balance()
        self.arm(pending, steps, priced_quote, self.opening)
        challenge = {"pins": self.pins, "ask_id": self.ask, "model": self.model, "tier": self.tier,
                     "prompt_sha256": [digest for _, digest in self.rows], "outputs": 3, "references": 0,
                     "price_before_start_usd": str(self.unit_usd), "total_usd": str(self.total_usd),
                     "corrected_plan_sha256": self.variant_sha, "prompt_set_sha256": self.prompt_set_sha,
                     "canceled_official_receipt_sha256": self.quote_sha, "live": self.live}
        expected = _publish_json(self.out / "review-ready.json", challenge)
        release = self.out / "release.json"
        deadline = asyncio.get_running_loop().time() + timeout
        while not release.is_file():
            assert asyncio.get_running_loop().time() < deadline, "No independent release for this native card"
            await asyncio.sleep(0.1)
        assert release.read_bytes() == expected, "The release does not match the armed card byte for byte"
        digest = sha256(expected).hexdigest()
        _publish_json(self.markers / f"release-{digest}.json", challenge)
        self.release_sha = digest
        self._record("release_accepted", approval_sha256=digest)

    async def seal_usage(self, usage_rows):
        summary = self.finish()
        ids = {f"ws:{task}" for task in self.tasks.values()}
        rows = [row for row in usage_rows if row.get("call_id") in ids]
        assert len(rows) == 3 and {row["call_id"] for row in rows} == ids
        assert all(row["status"] == "done" and row["tool"] == "text_to_image"
                   and row["reason"] == self.model and Decimal(str(row["amount_usd"])) == self.unit_usd for row in rows)
        delta = self.opening - await self.balance()
        assert abs(delta - (self.total_usd if self.live else Decimal(0))) <= Decimal("0.0001")
        summary.update(new_supplier_fees_usd=str(delta), wallet_delta_usd=str(delta), usage_rows=3,
                       usage_total_usd=str(self.total_usd), release_sha256=self.release_sha,
                       corrected_plan_sha256=self.variant_sha, prompt_set_sha256=self.prompt_set_sha,
                       canceled_official_receipt_sha256=self.quote_sha, live=self.live)
        self._record("wallet_and_usage", wallet_delta_usd=str(delta), usage_rows=3, usage_total_usd=str(self.total_usd))
        return summary
