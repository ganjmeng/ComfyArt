"""A single known historical image through the native Composer, quote and Cancel."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from aiohttp import web
from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import (
    _attached, _bind_open_project, _calls, _reply, _wait, local_agent, ws_forward,
)
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url


EDIT = "openai/gpt-image-2.6-flare/edit"
TEXT = "openai/gpt-image-2.6-flare/text-to-image"
SKILL = "creator-identity"
ANCHOR_SHA = "0b3c4e51f9d93905c2154a27ab7edf0dd0871745733a2d84fa1b42fa0ff32d1e"
BRIEF = json.loads(Path(os.environ["YEB_BRIEF"]).read_text(encoding="utf-8"))["qa_prompt"]
NAME = "turn2-03.png"
NOTE = "B 暗房田野。封面唯一内容参考，保留虚拟主持人身份、中文主英文辅及夜蓝琥珀色。"
LABEL = "B 暗房田野 · 独立小红书竖封"


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({model: host.FIXTURE[model] for model in (TEXT, EDIT)})
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    app_handle = web.Application._handle
    refused_attempts = []

    async def deny_paid(app, request):
        path = request.path
        if request.method == "POST" and path.startswith("/api/v3/") and path != "/api/v3/model/price":
            refused_attempts.append(path)
            return web.json_response({"error": "quote-only fixture"}, status=403)
        return await app_handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", deny_paid)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"][EDIT] = .1035
        state["refused_attempts"] = refused_attempts
        yield state


async def check_anchor(page, url):
    absolute = urljoin(page.url, url)
    assert urlsplit(absolute).hostname == "127.0.0.1"
    response = await page.request.get(absolute)
    assert response.ok
    material = await response.body()
    assert sha256(material).hexdigest() == ANCHOR_SHA
    with Image.open(BytesIO(material)) as png:
        pixels = png.size
        assert png.format == "PNG" and pixels == (2048, 1152)
    return {"sha256": ANCHOR_SHA, "pixels": pixels, "bytes": len(material)}


async def test_native_yebai_quote_cancel(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    anchor = Path(os.environ["YEB_ANCHOR"])
    assert sha256(anchor.read_bytes()).hexdigest() == ANCHOR_SHA
    out = Path(os.environ["MANUAL_QUOTE_OUT"])
    head, tree, dist = subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True
    ).splitlines()
    assert head == os.environ["YEB_PINNED_HEAD"]
    provider, state = local_agent
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_threshold", LocalLlmProvider._threshold.__get__(provider))
    arguments = {"skill": SKILL, "stage": 2, "count": 1, "refs": ["loose:0"], "ref_modes": ["content"],
                 "edit_model": EDIT, "model": TEXT, "prompt": BRIEF, "ratio": "3:4",
                 "width": 1536, "height": 2048, "size_lock": True}
    quote = {"require_confirmation": True, "steps": [
        {"tool": "generate_image", "text": LABEL, "arguments": arguments},
    ]}
    planned = []
    messages_seen = []
    browser_posts = []
    evidence = {"head": head, "tree": tree, "dist": dist, "brief": BRIEF, "brief_sha256": sha256(BRIEF.encode()).hexdigest(), "stage": 2,
                "anchor_name": NAME, "anchor_sha256": ANCHOR_SHA, "browser_posts": browser_posts,
                "planned_tool_calls": planned, "model_fixture_checkpoints": messages_seen,
                "loopback_supplier_quotes": mock_ws["quotes"], "loopback_supplier_submits": mock_ws["submits"],
                "loopback_supplier_refusals": mock_ws["refused_attempts"], "external_provider_requests": 0,
                "actual_spend_usd": "0"}

    def respond(messages, index):
        if index == 0:
            attached = _attached(messages)
            assert [(row["id"], row["name"]) for row in attached] == [("loose:0", NAME)], attached
            messages_seen.append({"attachment": "loose:0", "name": NAME})
            step = ("skill", {"action": "read", "name": SKILL})
        elif index == 1:
            step = ("quote_plan", quote)
        else:
            messages_seen.append({"model_received_after_cancel": messages[-1]["role"]})
            return _reply("本机报价已取消。")
        planned.append(step[0])
        result = _calls(step)
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"yebai-dry-{index}"
        return result

    state["respond"] = respond

    async with async_playwright() as p:
        engine = await p.chromium.launch()
        context = await engine.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light');localStorage.setItem('comfyart.e2e','1')")

        def see_post(response):
            path = urlsplit(response.url).path
            if response.request.method == "POST" and path.endswith(("/upload/image", "/send", "/answer", "/wavespeed/run")):
                browser_posts.append({"action": path.rsplit("/", 1)[-1], "status": response.status})

        page.on("response", see_post)
        try:
            await page.goto(app_url + "?project=p1099pairproof&new=1")
            composer = page.locator(".ca-composer__input")
            await composer.wait_for()
            await composer.fill("/创作者")
            skill_option = page.get_by_test_id("slash-menu").locator(f'button[data-skill="{SKILL}"]')
            await skill_option.click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            await _bind_open_project(page)
            upload = page.locator('.ca-composer input[type="file"][multiple]').first
            await upload.set_input_files({"name": NAME, "mimeType": "image/png", "buffer": anchor.read_bytes()})
            chips = page.locator('[data-testid="composer-capsule"][data-loose]')
            await expect(chips).to_have_count(1)
            panel = page.get_by_test_id("project-references")
            await expect(panel).to_be_visible()
            card = panel.get_by_test_id("project-reference-card")
            await expect(card).to_have_count(1)
            note = card.get_by_test_id("project-reference-note")
            await note.click()
            purpose = card.get_by_test_id("project-reference-note-input")
            await purpose.fill(NOTE)
            await purpose.press("Enter")
            await expect(note).to_have_text(NOTE)
            evidence["reference_shelf"] = await check_anchor(page, await chips.locator("img").get_attribute("src"))
            await page.screenshot(path=out / "01-saved-B-reference.jpg", quality=85, animations="disabled")
            composer = page.locator(".ca-composer__input")
            async with page.expect_response(lambda response: response.request.method == "POST" and urlsplit(response.url).path.endswith("/send")) as sent:
                await composer.fill(BRIEF)
                await composer.press("Enter")
            send = await sent.value
            posted = send.request.post_data_json
            assert send.ok and posted["text"] == BRIEF
            reference, = posted["refs"]
            assert (reference["id"], reference["name"]) == ("loose:0", NAME)
            evidence["composer_ref"] = {"id": reference["id"], "name": reference["name"]}
            quote_card = page.get_by_test_id("chat-inline-planquote").filter(has_text=LABEL)
            await expect(quote_card).to_be_visible(timeout=16000)
            evidence["native_quote_text"] = await quote_card.inner_text()
            await page.screenshot(path=out / "02-native-local-quote.jpg", quality=85, animations="disabled")
            first, = mock_ws["quotes"]
            assert first["model_id"] == EDIT
            assert first["input"].get("aspect_ratio") == "3:4" and first["input"].get("resolution") == "2k"
            assert first["input"].get("images") == ["ref-1"]
            assert not mock_ws["submits"] and not mock_ws["refused_attempts"]
            async with page.expect_response(lambda response: response.request.method == "POST" and urlsplit(response.url).path.endswith("/answer")) as cancelled:
                await quote_card.get_by_test_id("chat-inline-confirm-cancel").click()
            cancel = await cancelled.value
            assert cancel.ok and cancel.request.post_data_json["selected"] == ["cancel"]
            assert await _wait(lambda: state["result"] is not None, timeout=20)
            assert not mock_ws["submits"] and not mock_ws["refused_attempts"]
            assert planned == ["skill", "quote_plan"]
            await expect(page.locator(".ca-gen-card")).to_have_count(0)
            evidence["local_cancel"] = {"native_answer_status": cancel.status, "selection": "cancel"}
            await expect(card).to_have_count(1)
            await card.get_by_test_id("project-reference-menu").click()
            await page.get_by_role("button", name="放到画布", exact=True).click()
            images = page.locator('.tl-shape[data-shape-type="image"] img')
            await expect(images).to_have_count(1)
            [asset_url] = await page.evaluate("""() => {
                const editor = window.__caEditor;
                return editor.getCurrentPageShapes().filter(shape => shape.type === "image")
                    .map(shape => editor.getAsset(shape.props.assetId).props.src);
            }""")
            evidence["canvas_after_cancel"] = await check_anchor(page, asset_url)
            await page.evaluate("() => window.__caEditor.zoomToFit({animation:{duration:0}})")
            await expect(images).to_be_visible()
            await page.screenshot(path=out / "03-cancel-original-on-canvas.jpg", quality=85, animations="disabled")
            evidence["quote_plan"] = quote
            evidence["pass"] = True
        finally:
            if not evidence.get("pass"):
                await page.screenshot(path=out / "diagnostic.jpg", quality=85, animations="disabled")
            (out / "receipt.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
            await engine.close()
