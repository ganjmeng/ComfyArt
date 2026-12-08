"""Native M21 dual-reference delivery plumbing using the archived single-source video response."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from aiohttp import web
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import bot_turns, wavespeed
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from server import PromptServer
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
import test_e2e_comment_edit as host
from test_product_packaging_quote_e2e_959 import _send_text

from case_fixture import ACK, ANSWERS, BRIEF, PROMPT, QUESTIONS, RESULT, SKILL, TITLE, UPLOAD_TEXT, scripted
from delivery_receipts import verify_delivery_receipts

CASE = json.loads(Path(__file__).with_name("CASE.json").read_text())
MODEL = CASE["request"]["model"]
TASK = CASE["supplier_task"]
MIN_RUNNING_SLICES = 2


def file_sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,codec_name,width,height,duration,avg_frame_rate", "-of", "json", str(path),
    ], text=True))


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    assert os.environ["GATE"] == "1"
    original = Path(os.environ["REPLAY_ORIGINAL"])
    assert original.stat().st_size == CASE["archived_result"]["bytes"]
    assert file_sha(original) == CASE["archived_result"]["sha256"]
    vendor = {"events": [], "running_slices": 0, "uploads": [], "jobs": [], "input_urls": {}}
    upload_order = [*CASE["controls"], {**CASE["source"], "field": "reference_videos"}]
    models = {item["model_id"]: item for item in host.MODELS}
    models[MODEL] = copy.deepcopy(host.FIXTURE[MODEL])
    wavespeed._schema(models[MODEL])["properties"]["resolution"]["default"] = CASE["request"]["resolution"]
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    base_handle = web.Application._handle

    async def handle(app, request):
        path, method = request.path, request.method
        if path == "/api/v3/media/upload/binary" and method == "POST":
            expectation = upload_order[len(vendor["uploads"])]
            assert vendor["events"] == ["upload"] * len(vendor["uploads"])
            async for part in await request.multipart():
                if part.name == "file":
                    data = bytes(await part.read())
                    sha = hashlib.sha256(data).hexdigest()
                    assert sha == expectation["sha256"] and len(data) == expectation["bytes"]
                    assert part.filename == expectation["filename"]
                    vendor["events"].append("upload")
                    vendor["uploads"].append({"name": part.filename, "sha256": sha, "bytes": len(data)})
                    url = str(request.url.with_path(f"/cdn/{part.filename}").with_query(None))
                    vendor["input_urls"].setdefault(expectation["field"], []).append(url)
                    return web.json_response({"code": 200, "data": {"download_url": url}})
            raise web.HTTPBadRequest(text="expected a pinned media file")
        if path == "/api/v3/model/price" and method == "POST":
            assert vendor["events"] == ["upload"] * len(upload_order)
            payload = {name: value for name, value in CASE["request"].items() if name != "model"}
            vendor["input"] = {**payload, "prompt": PROMPT, **vendor["input_urls"]}
            assert await request.json() == {"model_id": MODEL, "input": vendor["input"]}
            vendor["events"].append("exact_reprice")
            return web.json_response({"code": 200, "data": {"discounted_price": CASE["fixture_prices_usd"]["post_start_reprice"], "currency": "USD"}})
        if path == f"/api/v3/{MODEL}" and method == "POST":
            assert vendor["events"] == ["upload"] * len(upload_order) + ["exact_reprice"]
            assert await request.json() == vendor["input"]
            vendor["events"].append("submit")
            vendor["jobs"].append(TASK)
            return web.json_response({"code": 200, "data": {"id": TASK, "status": "created"}})
        if path == f"/api/v3/predictions/{TASK}/result" and method == "GET":
            assert vendor["jobs"] == [TASK]
            completed = vendor["running_slices"] >= MIN_RUNNING_SLICES
            output = str(request.url.with_path("/cdn/archived-result.mp4").with_query(None))
            return web.json_response({"code": 200, "data": {"id": TASK, "status": "completed" if completed else "processing",
                                                            "outputs": [output] if completed else []}})
        if path == "/cdn/archived-result.mp4" and method == "GET":
            assert vendor["running_slices"] >= MIN_RUNNING_SLICES
            return web.FileResponse(original)
        if method == "POST" and path.startswith("/api/v3/"):
            pytest.fail("Unexpected loopback supplier POST")
        return await base_handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", handle)
    async for _local_fixture in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        assert urlsplit(wavespeed._base()).hostname == "127.0.0.1"
        yield vendor


async def source_and_video_shapes(page):
    return await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'video').map(s => {
      const asset = window.__caEditor.getAsset(s.props.assetId);
      return {shape:s.id, pixels:[asset?.props.w,asset?.props.h], src:asset?.props.src};
    })""")


async def test_archived_m21_remains_byte_exact(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    source = Path(os.environ["REPLAY_SOURCE"])
    out = Path(os.environ["REPLAY_OUT"])
    assert source.name == CASE["source"]["filename"] and file_sha(source) == CASE["source"]["sha256"]
    provider, state = local_agent
    state["respond"] = scripted(state)
    store = SqliteRunStore()
    origin = urlsplit(app_url)
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_models_for", LocalLlmProvider._models_for.__get__(provider))
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)
    real_request = LocalLlmProvider._request_json.__get__(provider)
    planner_request = provider._request_json
    real_mcp = LocalLlmProvider._mcp_call_tool.__get__(provider)
    real_confirm = provider._confirm_plan
    broadcast = bot_turns.broadcast
    browser_receipts, mcp_waits, confirms, finished = [], [], [], []
    prepared_send = []
    submit_cost = None

    async def request(session, method, url, **kwargs):
        address = urlsplit(url)
        if address.path != "/comfyart/mcp":
            return await planner_request(session, method, url, **kwargs)
        assert address.hostname == "127.0.0.1" and address.port == origin.port
        return await real_request(session, method, url, **kwargs)

    async def mcp(session, endpoint, tool, args):
        nonlocal submit_cost
        text, images = await real_mcp(session, endpoint, tool, args)
        if tool == "wait_generation":
            receipt = json.loads(text)
            mcp_waits.append(receipt["status"])
            if receipt["status"] == "running":
                mock_ws["running_slices"] += 1
        elif tool == "generate_video":
            receipt = json.loads(text)
            assert receipt["task_id"] == TASK
            submit_cost = receipt["provider_quote_usd"]
        return text, images

    async def confirm(spec, turn, handle, **kwargs):
        assert not mock_ws["events"]
        confirms.append({"state": spec["price_state"], "total": spec["total"], "line_count": len(spec["lines"])})
        return await real_confirm(spec, turn, handle, **kwargs)

    def observe_finished(event, payload):
        if event == "turn_done":
            finished.append(payload["status"])
        return broadcast(event, payload)

    monkeypatch.setattr(provider, "_request_json", request)
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(provider, "_mcp_call_tool", mcp)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(bot_turns, "broadcast", observe_finished)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def observe_receipt(response):
            if response.request.method == "POST" and urlsplit(response.url).path.endswith("/mcp_command_result"):
                assert response.status == 200
                browser_receipts.append(response.request.post_data_json["result"])

        page.on("response", observe_receipt)
        try:
            await page.goto(app_url + "?view=skills")
            wall = page.get_by_test_id("skills-wall")
            await wall.wait_for(timeout=12000)
            tile = wall.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
            await _bind_open_project(page)
            await _send_text(page, BRIEF)
            question = page.locator('[data-testid="question-dock"] .ca-q')
            await question.wait_for(timeout=20000)
            assert await question.count() == 1
            for item in QUESTIONS:
                block = question.locator(".ca-q__block").filter(has_text=item["prompt"])
                if not await block.count():
                    await question.locator(".ca-q__submit").click()
                await block.wait_for(timeout=7000)
                await block.evaluate("node => node.scrollIntoView({block:'nearest',behavior:'instant'})")
                assert not await block.locator(".ca-q__opt[data-on], .ca-q__rec").count()
                [letter] = ANSWERS[item["id"]]["selected"]
                index = ord(letter) - ord("A")
                choice = block.locator("button.ca-q__opt").nth(index)
                assert item["options"][index]["label"] in await choice.inner_text()
                await choice.click()
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as posted:
                await question.locator(".ca-q__submit").click()
            answered = await posted.value
            assert answered.status == 202 and answered.request.post_data_json["answers"] == ANSWERS
            await page.get_by_text(ACK, exact=True).wait_for(timeout=16000)
            assert not mock_ws["events"]
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(source))
            await page.locator(".ca-composer__chips").get_by_title(source.name, exact=True).wait_for(timeout=13000)
            [original] = await source_and_video_shapes(page)
            assert original["pixels"] == CASE["source"]["pixels"]
            original_response = await page.request.get(urljoin(app_url, original["src"]))
            assert original_response.ok and hashlib.sha256(await original_response.body()).hexdigest() == CASE["source"]["sha256"]
            state["source"] = original
            controls = Path(os.environ["REPLAY_CONTROLS"])
            for spec in reversed(CASE["controls"]):
                path = controls / spec["filename"]
                assert file_sha(path) == spec["sha256"]
                await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(path))
                await page.locator(".ca-composer__chips").get_by_title(path.name, exact=True).wait_for(timeout=13000)
            panel = page.get_by_test_id("project-references")
            await panel.wait_for(timeout=7000)
            names = [item["filename"] for item in reversed(CASE["controls"])]
            for index, name in enumerate(names, start=1):
                card = panel.get_by_test_id("project-reference-card").filter(has_text=name)
                assert await card.get_by_test_id("project-reference-draft-position").inner_text() == str(index)
            assert await panel.get_by_test_id("project-reference-card").count() == 2
            image_shapes = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                .filter(shape => shape.type === 'image').length""")
            assert image_shapes == 0
            assert await source_and_video_shapes(page) == [original]
            assert not mock_ws["events"]
            await page.screenshot(path=out / "native-prepared-references.png")

            async def bind_actual_refs(route):
                request = route.request
                assert urlsplit(request.url).netloc == origin.netloc
                body = request.post_data_json
                assert request.method == "POST" and body["text"] == UPLOAD_TEXT
                refs = body["refs"]
                identity = [(ref["name"], ref["id"], ref["kind"]) for ref in refs]
                assert identity == [(names[0], "loose:0", "image"), (names[1], "loose:1", "image"),
                                    (source.name, original["shape"], "video")]
                wire_sources = {ref["name"]: ref for ref in refs}
                for item in CASE["controls"]:
                    uploaded = await page.request.get(urljoin(app_url, wire_sources[item["filename"]]["src"]))
                    assert uploaded.ok and hashlib.sha256(await uploaded.body()).hexdigest() == item["sha256"]
                state["style_shapes"] = [wire_sources[item["filename"]]["id"] for item in CASE["controls"]]
                state["attachment_images"] = [(str(i), ref["name"], ref["id"], ref["src"])
                                              for i, ref in enumerate(refs, start=1) if ref["kind"] == "image"]
                state["source_position"] = str(next(i for i, ref in enumerate(refs, start=1) if ref["kind"] == "video"))
                prepared_send.append(identity)
                await route.fallback()

            await page.route("**/comfyart/bot/chats/*/send", bind_actual_refs)
            await _send_text(page, UPLOAD_TEXT)
            quote = page.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=20000)
            assert TITLE in await quote.inner_text() and "未打折标价估算" in await quote.inner_text()
            assert confirms == [{"state": "estimate", "total": "约 110 积分", "line_count": 1}]
            assert len(prepared_send) == 1 and state["style_shapes"] == ["loose:1", "loose:0"]
            assert not mock_ws["events"]
            await page.screenshot(path=out / "native-mixed-quote.png")
            await quote.get_by_test_id("chat-inline-confirm-ok").click()
            await page.get_by_text(RESULT, exact=True).wait_for(timeout=35000)
            assert await _wait(lambda: len(finished) == 2, timeout=7) and finished == ["done", "done"]
            delivery = verify_delivery_receipts(browser_receipts, TASK)
            assert mcp_waits == delivery["wait_states"]
            assert delivery["wait_states"].count("running") >= MIN_RUNNING_SLICES
            assert mock_ws["jobs"] == [TASK]
            assert mock_ws["events"] == ["upload", "upload", "upload", "exact_reprice", "submit"]
            assert submit_cost == CASE["fixture_prices_usd"]["post_start_reprice"]
            [retained, placed] = await source_and_video_shapes(page)
            assert retained == original and placed["shape"] == delivery["shape"] and placed["src"] == delivery["url"]
            response = await page.request.get(urljoin(app_url, delivery["url"]))
            assert response.ok
            target = out / "native-canvas-output.mp4"
            target.write_bytes(await response.body())
            assert file_sha(target) == CASE["archived_result"]["sha256"] and target.stat().st_size == CASE["archived_result"]["bytes"]
            media = probe(target)
            [track] = media["streams"]
            expected = CASE["archived_result"]
            assert track["codec_type"] == "video" and track["codec_name"] == expected["video_codec"]
            assert track["avg_frame_rate"] == expected["video_fps"] and [track["width"], track["height"]] == expected["pixels"]
            assert float(track["duration"]) == float(media["format"]["duration"]) == expected["seconds"]
            video = page.locator(f'[id="{placed["shape"]}"] video')
            await video.hover(timeout=12000)
            await page.wait_for_function("""(id) => {
                const video = document.getElementById(id)?.querySelector('video');
                return video && video.readyState >= 2 && video.currentTime > 0.1 && video.videoWidth > 0 && !video.paused;
            }""", arg=placed["shape"], timeout=12000)
            playback = await video.evaluate("""v => ({width:v.videoWidth,height:v.videoHeight,duration:v.duration,
                                                      muted:v.muted,readyState:v.readyState,playing:!v.paused})""")
            assert playback["muted"] is True and playback["playing"] is True
            await page.screenshot(path=out / "native-video-playback.png")
            evidence = {"verified": True, "scope": "merged Reference frontend with precise M21 backend; offline archived provider bytes", "source_sha256": CASE["source"]["sha256"],
                        "source_bytes": source.stat().st_size, "supplier_and_canvas_sha256": file_sha(target),
                        "supplier_and_canvas_bytes": target.stat().st_size, "media": media, "playback": playback,
                        "delivery": delivery, "loopback_events": mock_ws["events"], "loopback_uploads": mock_ws["uploads"], "loopback_jobs": len(mock_ws["jobs"]),
                        "canvas_image_shapes_before_quote": image_shapes, "retained_source_video_shapes_before_quote": 1,
                        "prepared_reference_send_order": prepared_send[0], "quote_style_order": state["style_shapes"],
                        "planner_attachment_source_position": state["source_position"],
                        "external_generation_requests": 0, "external_spend_usd": 0}
            head, tree, dist = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
            evidence["candidate"] = {"head": head, "tree": tree, "dist": dist}
            (out / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
        finally:
            _cancel_asks(state.get("chat") or "")
            await browser.close()
