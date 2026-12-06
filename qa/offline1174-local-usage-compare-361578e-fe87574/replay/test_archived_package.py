"""One native approval on pinned dist with archived original bytes and loopback suppliers."""
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit

from aiohttp import web
from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import paid_guard, wavespeed
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _all_ids, _calls, _last_tool_json, _reply
from test_e2e_comment_edit import FIXTURE
from replay import (
    BRIEF, MODE, OUT, SECONDS, SECRETS, LiveAudit, answer_question, approval, asks,
    check_pins, digest, expected_canvas_png, open_composer, real_host, save,
    save_canvas, ws_forward,
)

ARCHIVE = Path(os.environ["POSTER_ARCHIVE"])
STATIC = ARCHIVE / "live-6s-361578e-corrected"
MOTION = ARCHIVE / "recovery-live-6s-361578e"
MODELS = ("openai/gpt-image-2.6-flare/text-to-image", "bytedance/seedance-2.0/image-to-video")
ARCHIVED = json.loads((STATIC / "live-evidence.json").read_text())
STEPS = json.loads((STATIC / "approved-package.json").read_text())["quote"]["steps"]
QUESTION = next(block["input"] for message in ARCHIVED["transcript"] for block in message.get("blocks", [])
                if block.get("type") == "tool_use" and block["name"] == "ask_user")
LINEAGE = json.loads((STATIC / "verified-still-lineage.json").read_text())
MOTION_PROVENANCE = json.loads((MOTION / "provider-original-recovery.json").read_text())
ORIGINALS = {"still": STATIC / "still-original.png", "motion": MOTION / "motion-original.mp4"}
RAW_STILL = ORIGINALS["still"]
PLACED_STILL = os.environ.get("POSTER_PLACED_STILL")
if PLACED_STILL:
    ORIGINALS["still"] = Path(PLACED_STILL)
RESULT = "已把静帧与短循环放在画布上。"


def model_reply(messages, index):
    still_args, motion_args = [step["arguments"] for step in STEPS]
    if index == 0:
        result = _calls(("ask_user", QUESTION))
    elif index == 1:
        assert json.loads(messages[-1]["content"])["answers"] == ARCHIVED["initial"]["answer"]["answers"]
        result = _calls(("quote_plan", {"steps": STEPS}))
    elif index == 2:
        result = _calls(("generate_image", still_args))
    elif index == 3:
        [still_id] = _all_ids(messages)
        result = _calls(("wait_generation", {"ids": [still_id], "timeout_s": 40}))
    elif index == 4:
        [placed] = _last_tool_json(messages, "results")["results"]
        assert placed["placed"] and placed["generation_succeeded"]
        result = _calls(("animate_image", {**motion_args, "id": placed["placed_output"]["shape_id"]}))
    elif index == 5:
        _, motion_id = _all_ids(messages)
        result = _calls(("wait_generation", {"ids": [motion_id], "timeout_s": 40}))
    else:
        assert index == 6
        result = _reply(RESULT)
    for choice in result["choices"]:
        for call in choice["message"].get("tool_calls", []):
            call["id"] = f"archived-{index}-{call['id']}"
    return result


async def make_stubs():
    """Serve archived bytes via fresh local datasets and synthetic task handles."""
    media_app = web.Application(client_max_size=32 * 2**20)
    model_app = web.Application(client_max_size=8 * 2**20)
    events, planning, uploads = [], [], {}
    task_map = {"offline-still-1": "still", "offline-motion-1": "motion"}
    prices = dict(zip(MODELS, (.09, 1.296), strict=True))

    async def models(_request):
        rows = [deepcopy(FIXTURE[model]) for model in MODELS]
        [schema] = rows[1]["api_schema"]["api_schemas"]
        props = schema["request_schema"]["properties"]
        props["resolution"]["default"] = "720p"
        props["duration"] = {"minimum": 4, "maximum": 15, "default": 5}
        return web.json_response({"code": 200, "data": rows})

    async def price(request):
        body = await request.json()
        events.append(("price", body["model_id"], body["input"]))
        return web.json_response({"code": 200, "data": {"discounted_price": prices[body["model_id"]]}})

    async def submit(request):
        model = request.match_info["model"]
        assert model in MODELS
        payload = await request.json()
        events.append(("submit", model, payload))
        role = "still" if model == MODELS[0] else "motion"
        if role == "motion":
            assert payload["image"] == payload["last_image"] and set(uploads) == {payload["image"]}
        return web.json_response({"code": 200, "data": {"id": f"offline-{role}-1", "status": "created"}})

    async def poll(request):
        task = request.match_info["task"]
        role = task_map[task]
        suffix = ORIGINALS[role].suffix
        source = str(request.url.with_path(f"/fixture/{role}{suffix}"))
        return web.json_response({"code": 200, "data": {"id": task, "status": "completed", "outputs": [source]}})

    async def original(request):
        role, extension = request.match_info["name"].split(".")
        path = ORIGINALS[role]
        assert path.suffix == "." + extension and not request.headers.get("Authorization")
        events.append(("get_original", role))
        return web.FileResponse(path)

    async def upload(request):
        parts = await request.multipart()
        file = await parts.next()
        assert file.name == "file" and file.filename.endswith(".png")
        data = bytes(await file.read())
        assert await parts.next() is None and len(uploads) == 0
        url = str(request.url.with_path("/fixture/fresh-upload.png"))
        uploads[url] = data
        events.append(("upload", digest(data)))
        return web.json_response({"code": 200, "data": {"download_url": url}})

    async def llm_models(_request):
        return web.json_response({"data": [{"id": "archived-stub", "context_length": 32000}]})

    async def llm_chat(request):
        body = await request.json()
        response = model_reply(body["messages"], len(planning))
        planning.append(len(planning))
        return web.json_response(response)

    media_app.router.add_get("/api/v3/models", models)
    media_app.router.add_post("/api/v3/model/price", price)
    media_app.router.add_post("/api/v3/media/upload/binary", upload)
    media_app.router.add_get("/api/v3/predictions/{task}/result", poll)
    media_app.router.add_post("/api/v3/{model:.+}", submit)
    media_app.router.add_get("/fixture/{name}", original)
    model_app.router.add_get("/v1/models", llm_models)
    model_app.router.add_post("/v1/chat/completions", llm_chat)
    return TestServer(media_app), TestServer(model_app), events, planning, uploads


async def test_archived_one_start(real_host, ws_forward, monkeypatch):
    assert MODE == "archive" and SECONDS == 6 and not any(SECRETS)
    assert os.environ.get("GATE") == "1" and os.environ.get("LD_PRELOAD")
    assert BRIEF == ARCHIVED["brief"] and len(BRIEF) == 103
    assert STEPS[1]["source_step"] == 1 and STEPS[1]["arguments"]["duration"] == 6
    still_sha = LINEAGE["delivered_sha256" if PLACED_STILL else "provider_sha256"]
    assert digest(ORIGINALS["still"].read_bytes()) == still_sha
    assert digest(ORIGINALS["motion"].read_bytes()) == MOTION_PROVENANCE["sha256"]
    media, llm, events, planning, uploads = await make_stubs()
    data = {"pins": check_pins(), "exact_brief": BRIEF, "external_spend_usd": 0, "http": [], "seconds": SECONDS}
    data["original_provenance"] = {
        "still": {"fixture": "Archived locked canvas PNG" if PLACED_STILL else "Archived provider original PNG",
                  "sha256": still_sha, "bytes": ORIGINALS["still"].stat().st_size},
        "motion": {k: MOTION_PROVENANCE[k] for k in ("sha256", "bytes", "recovery")},
        "replay": "Read archived files from disk. No request to historical charges, tasks or signed URLs.",
    }
    async with media, llm:
        supplier = media.make_url("")
        monkeypatch.setenv("WAVESPEED_BASE_URL", str(supplier))
        monkeypatch.setenv("WAVESPEED_API_KEY", "loopback-stub")
        monkeypatch.setattr(wavespeed, "POLL_MIN", .01)
        write_settings(**{
            "bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
            "llm_mode": "custom", "bot-local-llm-url": str(llm.make_url("/v1")),
            "bot-model-local-llm": "archived-stub", "agent-budget-loop": True,
            "agent-credits-usd": 2.0, "memory-enabled": False, "proactive-memory": False,
            "proactive-skills": False, "proactive-review": False,
        })
        audit = LiveAudit(monkeypatch, supplier_origin=(supplier.scheme, supplier.raw_authority))

        def capture(response):
            path = urlsplit(response.url).path
            if response.request.method == "POST" and re.search(r"/(?:send|answer|wavespeed/run)$", path):
                data["http"].append({"path": path, "status": response.status, "body": response.request.post_data_json})

        async with async_playwright() as playwright:
            browser, page = await open_composer(playwright, real_host, ws_forward, monkeypatch)
            page.on("response", capture)
            try:
                composer = page.locator(".ca-composer__input")
                await composer.fill(BRIEF)
                async with page.expect_response(lambda r: r.request.method == "POST" and urlsplit(r.url).path.endswith("/send")) as action:
                    await composer.press("Enter")
                send = await action.value
                chat = urlsplit(send.url).path.split("/")[-2]
                assert send.status == 200 and send.request.post_data_json["text"] == BRIEF
                assert send.request.post_data_json["refs"] == []
                answered = await answer_question(page)
                assert answered["answer"] == ARCHIVED["initial"]["answer"]
                quote = page.get_by_test_id("chat-inline-planquote")
                await quote.wait_for(timeout=20000)
                await quote.screenshot(path=str(OUT / "one-quote.png"))
                [pending] = [b for b in asks(chat) if b.get("kind") == "plan_quote" and b.get("status") == "pending"]
                assert await quote.count() == 1 and len(pending["lines"]) == 2
                [priced] = audit.quotes
                assert priced["total_usd"] == pytest.approx(1.386)
                assert [event[:2] for event in events] == [("price", model) for model in MODELS]
                assert not audit.tasks and not uploads
                audit.approved = approval(priced["steps"], priced["rows"])
                await quote.get_by_test_id("chat-inline-confirm-ok").click()
                for _ in range(160):
                    if audit.terminal:
                        break
                    await asyncio.sleep(.25)
                assert audit.terminal and audit.terminal[-1]["status"] == "done", audit.terminal
                await page.get_by_text(RESULT, exact=True).wait_for(timeout=5000)
                assert [x["kind"] for x in asks(chat)] == ["question", "plan_quote"]
                [confirm] = [call for call in data["http"] if call["path"].endswith("/answer") and
                             call["body"].get("selected") == ["start"]]
                assert confirm["status"] == 202 and confirm["path"].endswith(f"/{pending['ask_id']}/answer")
                assert sum(call["path"].endswith("/wavespeed/run") for call in data["http"]) == 2
                assert paid_guard.requested_count(BRIEF) == 1
                data["canvas"] = await save_canvas(page, real_host, audit)
                placed_still = next(shape for shape in data["canvas"] if shape["kind"] == "image")
                for key in ("shape_id", "asset_id", "src"):
                    actual_key = {"shape_id": "shape", "asset_id": "asset"}.get(key, key)
                    assert audit.still_receipt[key] == placed_still[actual_key]
                assert (placed_still["width"], placed_still["height"]) == (1536, 2048)
                [uploaded] = uploads.values()
                assert digest(uploaded) == LINEAGE["delivered_sha256"] == audit.originals["still"]["placed_sha256"]
                assert digest(uploaded) != LINEAGE["provider_sha256"]
                [still_submit, motion_submit] = [event for event in events if event[0] == "submit"]
                assert [still_submit[1], motion_submit[1]] == list(MODELS)
                assert still_submit[2]["resolution"] == "2k"
                assert tuple(motion_submit[2][key] for key in ("duration", "aspect_ratio", "generate_audio")) == (6, "3:4", False)
                assert [event[0] for event in events if event[0] != "price"] == [
                    "submit", "get_original", "upload", "submit", "get_original",
                ]
                assert len(planning) == 7
                usage = await page.request.get(urljoin(real_host, "/comfyart/usage?include_unknown=1"))
                assert usage.ok
                data["local_usage"] = await usage.json()
                supplier_rows = [row for row in data["local_usage"]["items"] if row["detail"] in MODELS]
                assert sorted((row["detail"], row["amount_usd"]) for row in supplier_rows) == sorted(zip(MODELS, (.09, 1.296)))
                data["local_usage"]["supplier_record_count"] = len(supplier_rows)
                assert [(event[1], event[2]) for event in events if event[0] == "price"] == [
                    (entry["model"], entry["input"]) for entry in audit.price_http
                ]
                data["provider_posts"] = {"still": 1, "motion": 1, "upload": 1, "external": 0}
                data["confirmed_once"] = True
                data["recorded"] = True
            finally:
                save("native-package-evidence.json", {**data, **audit.evidence(), "stub_events": events})
                if not data.get("recorded"):
                    await page.screenshot(path=str(OUT / "diagnostic.png"), timeout=5000)
                await browser.close()


def test_lineage_rejects_upstream_file_and_wrong_receipt(tmp_path):
    original = RAW_STILL.read_bytes()
    fitted, fit = expected_canvas_png(original)
    assert digest(fitted) == LINEAGE["delivered_sha256"]
    assert tuple(fit.values()) == ((1664, 2224), (1536, 2053), (1536, 2048), (0, 5))
    audit = object.__new__(LiveAudit)
    audit.still_download_ref = {"filename": "file.png", "subfolder": "wavespeed", "type": "output"}
    audit.still_path = tmp_path / "file.png"
    audit.expected_still = fitted
    audit.originals = {"still": {}}
    receipt = {"kind": "image", "shape_id": "shape:actual", "asset_id": "asset:actual",
               "src": "/api/view?filename=file.png&subfolder=wavespeed&type=output"}
    delivery = {"placed": True, "generation_succeeded": True, "delivered": 1,
                "placed_output": receipt, "shapes": [receipt["shape_id"]], "urls": [receipt["src"]]}
    response = {"status": "done", "results": [delivery]}
    audit.still_path.write_bytes(original)
    with pytest.raises(AssertionError, match="independent recomputation"):
        audit.bind_still_receipt(response)
    audit.still_path.write_bytes(fitted)
    forged = deepcopy(response)
    bad = forged["results"][0]
    bad["placed_output"]["src"] = receipt["src"].replace("file.png", "substitute.png")
    bad["urls"] = [bad["placed_output"]["src"]]
    with pytest.raises(AssertionError):
        audit.bind_still_receipt(forged)
