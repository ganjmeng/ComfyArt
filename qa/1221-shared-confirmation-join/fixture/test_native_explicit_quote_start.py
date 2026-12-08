"""Complete a single explicit quote in Chromium with a local transport fixture."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from aiohttp import web
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import bot_turns
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _cancel_asks, _last_tool_json, _reply, _wait, local_agent, ws_forward
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url

ROOT = Path(__file__).parent
BRIEF = (ROOT / "brief.zh.txt").read_text().strip()
PROMPT = BRIEF.split("从描述直接出一张。", 1)[0]
SKILL = "naive-illustration"
MODEL = "midjourney/text-to-image"
PIXELS = (1024, 1024)
ARGS = {"skill": SKILL, "prompt": PROMPT, "count": 1, "ratio": "1:1", "refs": []}


def fixture_png():
    image = Image.new("RGB", PIXELS, "#16243b")
    canvas = ImageDraw.Draw(image)
    canvas.rectangle((55, 55, 969, 969), outline="#91adc8", width=5)
    title = ImageFont.load_default(size=66)
    subtitle = ImageFont.load_default(size=37)
    canvas.text((512, 448), "MOCK TRANSPORT", font=title, fill="white", anchor="mm")
    canvas.text((512, 555), "No provider image generation", font=subtitle, fill="#c8d8e6", anchor="mm")
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    models = {item["model_id"]: item for item in host.MODELS}
    models[MODEL] = host.FIXTURE[MODEL]
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    result_png = fixture_png()
    monkeypatch.setattr(host, "RESULT", result_png)
    handle = web.Application._handle
    refused = []
    timeline = []

    async def supplier(app, request):
        if request.method == "POST" and request.path.endswith("/answer"):
            body = await request.json()
            assert body["selected"] == ["start"]
            timeline.append("native_start_request")
        if request.method == "POST" and request.path.startswith("/api/v3/") and request.path != "/api/v3/model/price":
            if request.path != f"/api/v3/{MODEL}" or timeline != ["native_start_request"]:
                refused.append(request.path)
                return web.Response(status=403)
            timeline.append("local_provider_submit")
        return await handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", supplier)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"][MODEL] = 0.10
        state["refused"] = refused
        state["timeline"] = timeline
        state["result_png"] = result_png
        yield state


async def test_native_explicit_start_publishes_one_downloadable_image(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ["EXPLICIT_QUOTE_OUT"])
    provider, state = local_agent
    requests = []
    terminal = []
    canvas_requests = []
    original_request = provider._request_json
    original_broadcast = bot_turns.broadcast
    store = SqliteRunStore()

    async def capture_request(session, method, url, **kwargs):
        if url.endswith("/chat/completions"):
            [tool] = [item["function"] for item in kwargs["json_body"]["tools"] if item.get("function", {}).get("name") == "quote_plan"]
            assert tool["parameters"]["properties"]["require_confirmation"]["type"] == "boolean"
        return await original_request(session, method, url, **kwargs)

    def trace_finish(event, payload):
        if event == "turn_done":
            terminal.append(payload)
        return original_broadcast(event, payload)

    def respond(messages, index):
        if index == 0:
            name, args = "skill", {"action": "read", "name": SKILL}
        elif index == 1:
            assert _last_tool_json(messages, "instructions")["id"] == SKILL
            name = "quote_plan"
            args = {"require_confirmation": True, "steps": [{"tool": "generate_image", "text": "单张方形稚拙线稿",
                    "arguments": ARGS}]}
        elif index == 2:
            name, args = "generate_image", ARGS
        elif index == 3:
            ids = _last_tool_json(messages, "ids")["ids"]
            assert len(ids) == 1
            name, args = "wait_generation", {"ids": ids, "timeout_s": 15}
        else:
            assert index == 4
            return _reply("测试图片已放到画布。")
        requests.append(name)
        result = _calls((name, args))
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"quote-1213-{index}"
        return result

    state["respond"] = respond
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_threshold", LocalLlmProvider._threshold.__get__(provider))
    monkeypatch.setattr(provider, "_request_json", capture_request)
    monkeypatch.setattr(bot_turns, "broadcast", trace_finish)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                            service_workers="block", accept_downloads=True)
        page = await context.new_page()
        page.on("request", lambda req: canvas_requests.append(req.post_data_json)
                if req.method == "POST" and urlsplit(req.url).path.endswith("/wavespeed/run") else None)
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        try:
            await page.goto(app_url)
            settings = await page.request.get(urljoin(app_url, "/comfyart/wavespeed/confirm"))
            assert settings.ok and (await settings.json())["confirm_credits"] == 50
            assert provider._threshold() == 0.50
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            dialog = page.locator(f'[data-testid="skill-run-dialog"][data-skill="{SKILL}"]')
            await dialog.locator('input[data-key="note"][data-type="text"]').fill(BRIEF)
            await dialog.get_by_test_id("skill-run-go").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
            await _bind_open_project(page)
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            send = await sent.value
            assert send.status == 200 and send.request.post_data_json["text"] == BRIEF
            assert send.request.post_data_json["preset"]["id"] == "line" and not send.request.post_data_json.get("refs")
            card = page.get_by_test_id("chat-inline-planquote")
            await card.wait_for(timeout=15000)
            text = await card.inner_text()
            assert await card.count() == 1 and "10 积分" in text and "Midjourney" in text and "确认线" not in text
            assert requests == ["skill", "quote_plan"]
            assert len(mock_ws["quotes"]) == 1 and mock_ws["quotes"][0]["model_id"] == MODEL
            assert not any((mock_ws["submits"], mock_ws["refused"], mock_ws["timeline"], canvas_requests))
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            await page.screenshot(path=out / "quote-confirmation.png", animations="disabled")
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as replied:
                await card.get_by_test_id("chat-inline-confirm-ok").click()
            start = await replied.value
            assert start.status == 202 and start.request.post_data_json["selected"] == ["start"]
            assert await _wait(lambda: terminal, timeout=25)
            assert terminal[-1]["status"] == "done", terminal[-1]
            assert requests == ["skill", "quote_plan", "generate_image", "wait_generation"]
            assert not mock_ws["refused"] and mock_ws["timeline"] == ["native_start_request", "local_provider_submit"]
            [(model, wire)] = mock_ws["submits"]
            assert model == MODEL and wire["prompt"] == PROMPT and wire["aspect_ratio"] == "1:1", wire
            [issued] = canvas_requests
            assert issued["inputs"]["confirmed"] is True and issued["inputs"]["model"] == MODEL
            assert not any(wire.get(key) for key in ("refs", "images", "image", "mask", "base"))

            images = page.locator('.tl-shape[data-shape-type="image"]')
            await expect(images).to_have_count(1)
            [shape] = await page.evaluate("""() => {
              const editor = window.__caEditor;
              return editor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
                const asset = editor.getAsset(s.props.assetId);
                return {id: s.id, src: asset.props.src, width: asset.props.w, height: asset.props.h};
              });
            }""")
            assert (shape["width"], shape["height"]) == PIXELS
            placed = await page.request.get(urljoin(page.url, shape["src"]))
            assert placed.ok and await placed.body() == mock_ws["result_png"]
            await page.evaluate("() => { window.__caEditor.zoomToFit({animation: {duration: 0}}); }")
            await page.wait_for_function("""() => {
              const image = document.querySelector('.tl-shape[data-shape-type="image"] img');
              return image?.complete && image.naturalWidth === 1024;
            }""")
            await page.screenshot(path=out / "mock-canvas-delivery.png", animations="disabled")
            point = await page.evaluate("""id => {
              const e = window.__caEditor;
              return e.pageToScreen(e.getShapePageBounds(id).center).toJson();
            }""", shape["id"])
            await page.mouse.click(point["x"], point["y"], button="right")
            async with page.expect_download() as requested_download:
                await page.get_by_role("menuitem", name="下载", exact=True).click()
            download = await requested_download.value
            assert download.suggested_filename.endswith(".png") and await download.failure() is None
            downloaded = Path(await download.path()).read_bytes()
            assert downloaded == mock_ws["result_png"]
            assert len(mock_ws["submits"]) == len(canvas_requests) == 1

            pin = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
            proof = {"passed": True, "pins": pin, "threshold_credits": 50, "quote_credits": 10,
                     "quoted_model": mock_ws["quotes"][0]["model_id"], "submitted_model": model,
                     "driver": "scripted planner and loopback-only mock supplier", "card_text": text,
                     "pre_start_submits": 0, "start_http": start.status, "selected": ["start"],
                     "wire_prompt_sha256": sha256(wire["prompt"].encode()).hexdigest(), "wire_aspect_ratio": "1:1",
                     "timeline": mock_ws["timeline"], "loopback_submits": 1, "canvas_images": 1,
                     "mock_provider_price_requests": len(mock_ws["quotes"]), "synthetic_media": True,
                     "provider_png_sha256": sha256(mock_ws["result_png"]).hexdigest(),
                     "canvas_asset_png_sha256": sha256(await placed.body()).hexdigest(),
                     "browser_download_png_sha256": sha256(downloaded).hexdigest(),
                     "pixels": list(PIXELS), "real_supplier_requests": 0, "external_spend_usd": 0}
            (out / "synthetic-transport-fixture.png").write_bytes(mock_ws["result_png"])
            (out / "evidence.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n")
        finally:
            _cancel_asks(state.get("chat") or "")
            await browser.close()
