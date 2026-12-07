"""Replay the approved supplier JPEG through the existing release and canvas flow."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import APIRequestContext

import isolated_release as prior
from isolated_release import app_url, local_agent, mock_ws, ws_forward  # noqa: F401
from replay_payload import archived_jpeg

FIXTURE = Path(os.environ["KIGU_RAW_FIXTURE"])
assert Path(prior.__file__).resolve() == FIXTURE / "isolated_release.py"


async def test_archived_seedream_after_exact_bytes(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ["KIGU_AFTER_OUT"])
    raw, supplier_mime = archived_jpeg(FIXTURE)
    planner_spec = spec_from_file_location("isolated_seedream_after_planner", FIXTURE / "case_fixture.py")
    planner = module_from_spec(planner_spec)
    planner_spec.loader.exec_module(planner)
    monkeypatch.setattr(prior, "frozen", planner)
    canvas_requests = []
    get = APIRequestContext.get

    async def record_canvas(context, url, **kwargs):
        response = await get(context, url, **kwargs)
        address = urlsplit(str(url))
        if address.path.endswith("/view"):
            assert address.scheme == "http" and address.hostname == "127.0.0.1"
            extension = Path(parse_qs(address.query)["filename"][0]).suffix
            canvas_requests.append({"extension": extension, "mime": response.headers["content-type"], "http": response.status})
        return response

    monkeypatch.setattr(APIRequestContext, "get", record_canvas)
    await prior.test_kigu_after_once(app_url, mock_ws, local_agent, ws_forward, monkeypatch)
    evidence = json.loads((out / "evidence.json").read_text())
    paid = json.loads((FIXTURE / "paid-evidence.json").read_text())
    for key in ("pins", "role", "stage", "model", "tier", "intake_answers", "scenario_sha256", "official_quote_sha256",
                "requested_pixels", "delivered_pixels", "physical_dimensions_match", "canvas_sha256", "supplier_fixture"):
        assert evidence[key] == paid[key]
    assert evidence["verified"] and evidence["billing_is_local_simulation"] and evidence["physical_dimensions_match"]
    assert evidence["supplier_submits"] == evidence["native_starts"] == evidence["canvas_images"] == 1
    assert evidence["supplier_uploads"] == evidence["source_count"] == evidence["stage_two_quotes"] == 0
    assert evidence["external_requests"] == evidence["actual_external_cost_usd"] == 0
    [canvas] = canvas_requests
    assert canvas["mime"] == "image/jpeg" and canvas["http"] == 200 and canvas["extension"] in {".jpg", ".jpeg"}
    assert (out / "supplier-original.jpg").read_bytes() == (out / "canvas-original.jpg").read_bytes() == raw
    source = evidence["supplier_fixture"]
    assert source["upstream_content_type"] == supplier_mime and source["sha256"] == sha256(raw).hexdigest()
    (out / "raw-replay-evidence.json").write_text(json.dumps({
        "mode": "credential_free_native_loopback_replay", "pins": evidence["pins"], "stage": 1, "role": evidence["role"],
        "scenario_sha256": evidence["scenario_sha256"], "official_quote_sha256": evidence["official_quote_sha256"],
        "supplier": source, "canvas": {**canvas, "pixels": evidence["delivered_pixels"], "sha256": evidence["canvas_sha256"]},
        "matches_paid_original_and_canvas_bytes": True, "stage_two_quotes": 0, "loopback_jobs": 1,
        "external_requests": 0, "real_spend_usd": "0",
    }, ensure_ascii=False, indent=2) + "\n")
