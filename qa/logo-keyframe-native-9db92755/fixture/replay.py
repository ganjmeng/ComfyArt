"""Frozen #38 keyframe with the existing #30 Local/Chromium loopback fixtures."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward
from ComfyArt.api import bot_asks
from test_e2e_fullapp_982 import _add_flare_models

OUT = Path(os.environ["PACKAGING_QA_OUT"])
CASE = json.loads(Path(__file__).resolve().with_name("CASE.json").read_text())
ORIGINAL = Path(os.environ["LOGO_ARCHIVED_PNG"]).read_bytes()
PIN = {"head": "9db927553255a86a232e4efd698da977db7cac9e",
       "tree": "6c5662f159610ab2b9987ed839bb383d95eea6c5",
       "dist": "74d0b8fd4e5b19d719248280999ebab5097191b7"}
SKILL = "logo-animation"
MODEL = "openai/gpt-image-2.6-flare/text-to-image"


class Logo:
    def __init__(self):
        self.phase = 0
        self.issued = []
        self.waited = None

    def call(self, tool, arguments):
        reply = shared._calls((tool, arguments))
        self.issued.append(tool)
        reply["choices"][0]["message"]["tool_calls"][0]["id"] = f"logo-replay-{len(self.issued)}"
        return reply

    def respond(self, messages):
        phase = self.phase
        self.phase += 1
        if phase == 0:
            assert CASE["brief"] in shared._messages_text(messages)
            return self.call("skill", {"action": "read", "name": SKILL})
        if phase == 2 or phase == 3:
            card, picks = CASE["cards"][phase-2], CASE["picks"][phase-2]
            answered = shared._last_tool_json(messages, "answers")["answers"]
            assert {key: row["selected"] for key, row in answered.items()} == {
                field["id"]: [field["options"][pick]["id"]] for field, pick in zip(card, picks, strict=True)
            }
        if phase in (1, 2):
            return self.call("ask_user", {"questions": CASE["cards"][phase-1], "page_count": 1})
        args = {"skill": SKILL, "ratio": "16:9", "count": 1, "prompt": CASE["reconstructed_prompt"]}
        if phase == 3:
            return self.call("quote_plan", {"steps": [
                {"tool": "generate_image", "text": "16:9 静态关键帧（定帧画面）", "arguments": args},
            ]})
        if phase == 4:
            return self.call("generate_image", args)
        if phase == 5:
            [holder] = shared._all_ids(messages)
            return self.call("wait_generation", {"ids": [holder]})
        if phase == 6:
            [self.waited] = shared._last_tool_json(messages, "results")["results"]
            assert self.waited["placed"] and self.waited["generation_succeeded"]
            return self.call("ask_user", {"questions": CASE["cards"][2], "page_count": 1})
        return shared._reply("定帧关键帧等待确认。")


@pytest.fixture(autouse=True)
def archived_media(monkeypatch):
    assert sha256(ORIGINAL).hexdigest() == CASE["historical_png_sha256"]
    with Image.open(BytesIO(ORIGINAL)) as image:
        assert image.format == "PNG" and list(image.size) == CASE["historical_png_pixels"]
    _add_flare_models(monkeypatch)
    monkeypatch.setattr(shared, "Script", Logo, raising=False)

    def result(model, body):
        if model != MODEL or body.get("aspect_ratio") != "16:9" or body.get("images"):
            return None
        return ORIGINAL, {"role": "historical-keyframe", "pixels": CASE["historical_png_pixels"], "ratio": "16:9"}

    monkeypatch.setattr(shared, "mounted_result", result, raising=False)


async def snapshot_question(page, index):
    dock = await shared.wait_dock(page, timeout=16000)
    card = dock.filter(has_text=CASE["cards"][index][0]["prompt"])
    await card.wait_for(timeout=8000)
    snap = await shared.read_page(card)
    questions = CASE["cards"][index]
    assert snap["prompts"] == [q["prompt"] for q in questions]
    assert snap["selected"] == [0] * len(questions) and all(snap["placeholders"])
    inputs = card.locator(".ca-q__block input.ca-q__input")
    assert await inputs.count() == len(questions)
    snap["editable"] = [await inputs.nth(i).is_editable() for i in range(len(questions))]
    assert all(snap["editable"])
    return card, snap


async def select_options(page, chat, card, index):
    for i, choice in enumerate(CASE["picks"][index]):
        await shared.select_on_block(card, i, choice)
    body = card.get_by_test_id("question-body")
    submit = card.locator(".ca-q__submit")
    title = CASE["cards"][index][0]["prompt"]
    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as response:
        for _ in range(6):
            if not await submit.count():
                break
            if await body.count():
                await body.evaluate("el => { el.scrollTop = el.scrollHeight }")
            await submit.click(timeout=2500)
            if await shared._wait(lambda: any(b.get("kind") == "question" and b.get("status") == "answered"
                                              and b["questions"][0]["prompt"] == title
                                              for b in shared.block_list(chat)), timeout=0.5):
                break
    answer = await response.value
    assert answer.status == 202
    return answer.request.post_data_json["answers"]


async def test_frozen_logo_keyframe_main(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == [
        PIN[k] for k in ("head", "tree", "dist")]
    script, requests, blocked = scripted_llm
    mock_ws["price"][MODEL] = .09
    shared.write_settings(**{"bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
                             "llm_mode": "official", "llm_provider": "deepseek", "agent-credits-usd": 2.0,
                             "agent-budget-loop": True, "memory-enabled": False, "proactive-memory": False,
                             "proactive-skills": False, "proactive-review": False})
    evidence = {"pins": PIN, "historical_head": CASE["historical_head"], "brief": CASE["brief"],
                "prompt_source": CASE["prompt_source"], "cards": [], "answers": [], "browser_posts": []}
    chat = None
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path="/usr/bin/chromium")
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        page.on("response", lambda r: evidence["browser_posts"].append({"path": urlsplit(r.url).path, "http": r.status})
                if r.request.method == "POST" and re.search(r"/(?:send|answer|continue|wavespeed/run)$", urlsplit(r.url).path) else None)
        try:
            await page.goto(local_app)
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for()
            assert not await page.get_by_test_id("skill-run-dialog").count()
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
            composer = page.locator(".ca-composer__input")
            await composer.fill(CASE["brief"])
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as response:
                await composer.press("Enter")
            sent = await response.value
            assert sent.ok and not sent.request.post_data_json.get("refs")
            chat = urlsplit(sent.url).path.split("/")[-2]
            for index in range(2):
                card, snap = await snapshot_question(page, index)
                evidence["cards"].append(snap)
                assert not mock_ws["quotes"] and not mock_ws["submits"] and not mock_ws["uploads"]
                await card.screenshot(path=str(OUT / f"0{index+1}-intake.png"))
                evidence["answers"].append(await select_options(page, chat, card, index))

            quote_card = await shared.wait_card(page, chat)
            [quote] = shared.pending_quote(chat)
            assert len(quote["lines"]) == 1 and not mock_ws["submits"]
            evidence["quote"] = quote
            await quote_card.screenshot(path=str(OUT / "03-static-quote.png"))
            evidence["start"] = await shared.confirm(page, quote_card, quote["ask_id"])

            hold, snap = await snapshot_question(page, 2)
            assert await hold.locator(".ca-q__submit").is_disabled()
            [pending] = [b for b in shared.block_list(chat) if b.get("kind") == "question" and b.get("status") == "pending"]
            assert pending["questions"][0]["prompt"] == "这张定帧关键帧可以锁定吗？"
            evidence["pending_lock"] = {"snapshot": snap, "status": pending["status"], "submitted": False}
            await hold.screenshot(path=str(OUT / "04-unanswered-lock.png"))
            [image] = await shared.canvas_images(page)
            assert script.waited["shapes"] == [image["id"]]
            png = await page.request.get(urljoin(page.url, image["src"]))
            assert png.ok
            delivered = await png.body()
            with Image.open(BytesIO(delivered)) as decoded:
                assert decoded.format == "PNG" and list(decoded.size) == image["pixels"]
            assert delivered == ORIGINAL and image["pixels"] == CASE["historical_png_pixels"]
            (OUT / "delivered.png").write_bytes(delivered)
            evidence["delivery"] = {"mime": "image/png", "pixels": image["pixels"],
                                    "display_pixels": image["display"], "sha256": sha256(delivered).hexdigest(),
                                    "same_bytes_as_historical": True, "resized": False}
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(OUT / "05-canvas-and-pending-lock.png"))
            assert not blocked and not shared.pending_quote(chat) and not mock_ws["uploads"]
            assert len(mock_ws["quotes"]) == len(mock_ws["submits"]) == 1
            [(model, payload)] = mock_ws["submits"]
            assert model == mock_ws["quotes"][0]["model_id"] == MODEL
            assert payload["aspect_ratio"] == "16:9" and not payload.get("images")
            assert script.issued == ["skill", "ask_user", "ask_user", "quote_plan", "generate_image",
                                     "wait_generation", "ask_user"]
            assert not [r for r in evidence["browser_posts"] if r["path"].endswith(("/continue", f"/{pending['ask_id']}/answer"))]
            evidence["passed"] = True
        finally:
            evidence.update(supplier=mock_ws, planner_requests=requests, tool_sequence=script.issued,
                            external_requests=blocked, transcript=shared.block_list(chat) if chat else [])
            shared.save("evidence.json", evidence)
            try:
                if not evidence.get("passed"):
                    await page.screenshot(path=str(OUT / "diagnostic.png"), timeout=5000)
            finally:
                if chat and (active := shared.bot_turns.ACTIVE_TURNS.get(chat)):
                    active.handle.stop_requested = True
                    bot_asks.cancel_chat_asks(chat)
                    await shared._wait(lambda: chat not in shared.bot_turns.ACTIVE_TURNS, timeout=4)
                await browser.close()
