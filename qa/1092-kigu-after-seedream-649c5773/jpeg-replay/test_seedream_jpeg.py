"""Serve an accepted, recovered Seedream result with genuine JPEG MIME over loopback."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from aiohttp import web
from PIL import Image
from playwright.async_api import APIRequestContext
import pytest

import test_after_once as prior
import test_e2e_comment_edit as host
from test_after_once import app_url, local_agent, ws_forward  # noqa: F401

SHA = "fc9b9d65ff5f27ab90d282714140adccecb66bc5152427443ceb27c2eb19d918"
PIXELS = [2048, 2048]
MIME = "image/jpeg"
RESULT_FILE = "/cdn/seedream-after-original.jpg"
RELEASE_FIXTURE = Path(os.environ["KIGU_EXACT_RELEASE_FIXTURE"])
assert Path(prior.__file__).resolve() == RELEASE_FIXTURE / "test_after_once.py"


def digest(raw):
    return sha256(raw).hexdigest()


def verified_recovery():
    root = Path(os.environ["KIGU_PAID_JPEG_ARCHIVE"])
    recovery = json.loads((root / "read-only-recovery.json").read_text())
    paid = json.loads((root / "evidence.json").read_text())
    [accepted] = [row for row in paid["transport"] if row["event"] == "generation_accepted"]
    assert recovery["read_only"] and recovery["status"] == "completed" and recovery["task"] == accepted["task"]
    assert recovery["supplier_generation_submits"] == recovery["supplier_uploads"] == recovery["stage_two_quotes"] == 0
    raw = (root / "supplier-recovered-original.jpg").read_bytes()
    assert len(raw) == recovery["bytes"] and digest(raw) == recovery["sha256"] == SHA
    with Image.open(BytesIO(raw)) as image:
        assert image.format == recovery["format"] == "JPEG" and list(image.size) == recovery["pixels"] == PIXELS
        image.verify()
    return paid, raw


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    _, raw = verified_recovery()

    @pytest.fixture
    async def jpeg_supplier(monkeypatch, fresh_user_dir):
        original = web.Application._handle
        transfer = []

        async def handle(app, request):
            if request.method == "GET" and request.path == "/api/v3/predictions/task1/result":
                url = str(request.url.with_path(RESULT_FILE).with_query(None))
                return web.json_response({"code": 200, "data": {"id": "task1", "status": "completed", "outputs": [url]}})
            if request.method == "GET" and request.path == RESULT_FILE:
                transfer.append("jpeg_raw_stream")
                return web.Response(body=raw, content_type=MIME)
            return await original(app, request)

        monkeypatch.setattr(web.Application, "_handle", handle)
        async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
            state.update(uploads={}, fixture_sha256=[SHA], jpeg_transfer=transfer)
            yield state

    monkeypatch.setattr(prior, "baseline_mock_ws", jpeg_supplier)
    async for state in prior.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        yield state


class ReplayJPEGOnly(prior.ReleasedOneImage):
    async def request(self, session, method, url, *args, **kwargs):
        if not self.output_url or str(url) != self.output_url:
            return await super().request(session, method, url, *args, **kwargs)
        assert not self.live and method.upper() == "GET" and self.task == "task1" and not self.original
        address = urlsplit(str(url))
        assert address.scheme == "http" and address.hostname == "127.0.0.1" and address.path == RESULT_FILE
        assert not any(item.lower() == "authorization" for item in session.headers)
        assert not any(item.lower() == "authorization" for item in (kwargs.get("headers") or {}))
        kwargs["allow_redirects"] = False
        response = await self.upstream(session, method, url, *args, **kwargs)
        assert response.status == 200 and response.content_type == MIME
        raw = await response.read()
        assert digest(raw) == SHA
        with Image.open(BytesIO(raw)) as image:
            assert image.format == "JPEG" and list(image.size) == PIXELS
            image.verify()
        with (self.out / "supplier-original.jpg").open("xb") as artifact:
            artifact.write(raw)
        self.original = {"pixels": PIXELS, "sha256": SHA, "bytes": len(raw), "format": "JPEG", "mime": MIME}
        self.record("supplier_original", **self.original)
        return response


async def test_seedream_after_native_jpeg(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ["KIGU_AFTER_OUT"])
    assert os.environ["KIGU_AFTER_MODE"] == "simulate-release" and os.environ["GATE"] == "1"
    assert not ({"KIGU_AUTH_FILE", "SONA_AUTH_FILE", "DEEPSEEK_API_KEY", "HTTPS_PROXY"} & os.environ.keys())
    paid, raw = verified_recovery()
    planner_spec = spec_from_file_location("seedream_after_fixture", RELEASE_FIXTURE / "case_fixture.py")
    planner = module_from_spec(planner_spec)
    planner_spec.loader.exec_module(planner)
    monkeypatch.setattr(prior, "frozen", planner)
    monkeypatch.setattr(prior, "ReleasedOneImage", ReplayJPEGOnly)
    canvas_observed = []
    get = APIRequestContext.get

    async def track_local_image(context, url, **kwargs):
        response = await get(context, url, **kwargs)
        address = urlsplit(str(url))
        if address.path.endswith("/view"):
            assert address.scheme == "http" and address.hostname == "127.0.0.1"
            filename = parse_qs(address.query)["filename"][0]
            canvas_observed.append({"extension": Path(filename).suffix, "mime": response.headers["content-type"], "http": response.status})
        return response

    monkeypatch.setattr(APIRequestContext, "get", track_local_image)
    await prior.test_kigu_after_once(app_url, mock_ws, local_agent, ws_forward, monkeypatch)
    evidence = json.loads((out / "evidence.json").read_text())
    for field in ("pins", "scenario_sha256", "model", "tier", "stage", "role", "prompt_sha256", "intake_answers"):
        assert evidence[field] == paid[field]
    assert evidence["verified"] and evidence["physical_dimensions_match"]
    assert evidence["requested_pixels"] == evidence["delivered_pixels"] == PIXELS
    assert evidence["source_count"] == evidence["supplier_uploads"] == evidence["stage_two_quotes"] == 0
    assert evidence["supplier_submits"] == evidence["canvas_images"] == evidence["native_starts"] == 1
    assert evidence["external_requests"] == evidence["actual_external_cost_usd"] == 0
    assert mock_ws["jpeg_transfer"] == ["jpeg_raw_stream"]
    [canvas] = canvas_observed
    assert canvas["mime"] == MIME and canvas["http"] == 200 and canvas["extension"] in {".jpg", ".jpeg"}
    # The older test's filename is staging-only; the app URL and actual bytes above define the format.
    (out / "canvas-original.png").rename(out / "canvas-original.jpg")
    assert (out / "supplier-original.jpg").read_bytes() == (out / "canvas-original.jpg").read_bytes() == raw
    (out / "jpeg-replay-evidence.json").write_text(json.dumps({
        "pins": evidence["pins"], "stage": 1, "mode": "credential_free_native_loopback_replay",
        "supplier": {"format": "JPEG", "served_local_mime": MIME, "sha256": SHA, "pixels": PIXELS},
        "native_canvas": {**canvas, "sha256": SHA, "pixels": PIXELS},
        "byte_for_byte": True, "physical_dimensions_match": True, "loopback_jobs": 1,
        "stage_two_quotes": 0, "external_requests": 0, "real_spend_usd": "0",
        "live_difference": "Replay accepts the pinned JPEG; the original live QA guard asserted PNG before saving and placement was not verified.",
    }, indent=2) + "\n")
