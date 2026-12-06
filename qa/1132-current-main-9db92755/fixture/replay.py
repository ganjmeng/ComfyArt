"""#41 archived inputs under the shared #30 native browser fixture."""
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
from test_a_class_fullapp_e2e_911 import _attached
from test_e2e_fullapp_982 import _add_flare_models

OUT = Path(os.environ["PACKAGING_QA_OUT"])
ARCHIVE = Path(os.environ["CRAYON_ARCHIVE"])
PIN = {"head": "9db927553255a86a232e4efd698da977db7cac9e",
       "tree": "6c5662f159610ab2b9987ed839bb383d95eea6c5",
       "dist": "74d0b8fd4e5b19d719248280999ebab5097191b7"}
SKILL = "crayon-sketch"
REF = ARCHIVE / "ref2-target-face.png"
RAW = ARCHIVE / "ws_dd721c67a4dd_0.png"
REF_SHA = "1ca4563947ecac9dfd1f11570aad06b52aee669f0f8bb69cd5c2a57f84154c64"
RAW_SHA = "7a70828ca67ba8ba3dfb0a862041539be8495a47fb85403aef8ce6abc962586c"
MODEL = "openai/gpt-image-2.6-flare/edit"
BRIEF = json.loads((ARCHIVE / "billing.json").read_text())["agent_runs_slim"][0]["goal"]
CARD = json.loads((ARCHIVE / "turn1-card.json").read_text())
STEMS = ["这张蜡笔肖像用哪个构图比例？", "纸面底纹想要哪种？", "笔触与点缀色怎么定？"]
FIELDS = ["ratio", "paper", "stroke_palette"]
LABELS = ["3:4 竖版", "暖米白细纹纸", "干黑蜡笔线 + 赭黄点缀"]
PROMPT = ("Transform the person from the reference photo into one children's picture-book crayon portrait. "
          "Keep their face, expression, hairstyle, glasses and recognizable silhouette. Use rough dry black "
          "crayon outlines on fine-grained warm ivory paper, with a muted ochre accent and simple flat 2D shapes. "
          "Portrait composition and generous clean negative space. No added text, border, branding or watermark.")
TITLE = "潦草蜡笔肖像（3:4，暖米白细纹纸，干黑蜡笔线 + 赭黄点缀）"
FINISH = "已交付一张 3:4 潦草蜡笔肖像。"


def frozen_questions():
    assert all(text in CARD["text"] for text in STEMS)
    result = []
    for i, (field, stem) in enumerate(zip(FIELDS, STEMS, strict=True)):
        options = []
        for row in CARD["options"][i*5:i*5+5]:
            oid, name, description = row["text"].split("\n", 2)
            options.append({"id": oid, "label": name, "description": description})
        assert options[0]["label"] == LABELS[i]
        result.append({"id": field, "prompt": stem, "options": options, "allow_other": True})
    return result


class Crayon:
    def __init__(self):
        self.phase = "skill"
        self.product = None
        self.answer = None
        self.waited = None
        self.issued = []

    def call(self, tool, args, phase):
        self.phase = phase
        reply = shared._calls((tool, args))
        self.issued.append(tool)
        reply["choices"][0]["message"]["tool_calls"][0]["id"] = f"crayon-{len(self.issued)}"
        return reply

    def respond(self, messages):
        if self.phase == "skill":
            assert BRIEF in shared._messages_text(messages)
            [self.product] = list(dict.fromkeys(asset["id"] for asset in _attached(messages)))
            return self.call("skill", {"action": "read", "name": SKILL}, "ask")
        if self.phase == "ask":
            return self.call("ask_user", {"questions": frozen_questions(), "page_count": 1}, "quote")
        args = {"skill": SKILL, "count": 1, "ratio": "3:4", "prompt": PROMPT,
                "refs": [self.product], "ref_modes": ["content"]}
        if self.phase == "quote":
            self.answer = shared._last_tool_json(messages, "answers")["answers"]
            assert {k: a["selected"] for k, a in self.answer.items()} == {key: ["A"] for key in FIELDS}
            return self.call("quote_plan", {"steps": [
                {"text": TITLE, "tool": "generate_image", "arguments": args}]}, "generate")
        if self.phase == "generate":
            return self.call("generate_image", args, "wait")
        if self.phase == "wait":
            [holder] = shared._all_ids(messages)
            return self.call("wait_generation", {"ids": [holder]}, "done")
        assert self.phase == "done"
        [self.waited] = shared._last_tool_json(messages, "results")["results"]
        self.phase = "closed"
        return shared._reply(FINISH)


@pytest.fixture(autouse=True)
def archived_media(monkeypatch):
    original = RAW.read_bytes()
    assert sha256(original).hexdigest() == RAW_SHA and sha256(REF.read_bytes()).hexdigest() == REF_SHA
    _add_flare_models(monkeypatch)
    monkeypatch.setattr(shared, "Script", Crayon, raising=False)

    def result(model, body):
        if model != MODEL or body.get("aspect_ratio") != "3:4" or body.get("resolution") != "2k":
            return None
        return original, {"role": "historical-crayon", "pixels": [1664, 2224], "ratio": "3:4"}

    monkeypatch.setattr(shared, "mounted_result", result, raising=False)


async def get_png(page, image):
    response = await page.request.get(urljoin(page.url, image["src"]))
    assert response.ok
    return await response.body()


async def test_crayon_frozen_current_main(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == [
        PIN[k] for k in ("head", "tree", "dist")]
    script, requests, blocked = scripted_llm
    terminals, continue_posts = [], []
    broadcast = shared.bot_turns.broadcast

    def capture(event, payload):
        if event == "turn_done":
            terminals.append(payload.copy())
        broadcast(event, payload)

    monkeypatch.setattr(shared.bot_turns, "broadcast", capture)
    mock_ws["price"][MODEL] = .1035
    shared.write_settings(**{"bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
                             "llm_mode": "official", "llm_provider": "deepseek", "agent-credits-usd": 2.0,
                             "agent-budget-loop": True, "memory-enabled": False, "proactive-memory": False,
                             "proactive-skills": False, "proactive-review": False})
    evidence = {"pins": PIN, "historical_head": "f612bcb6b9cecf5e8dd2f4f570f8cba5712ef84f",
                "brief": BRIEF, "reference_sha256": REF_SHA, "historical_provider_png_sha256": RAW_SHA}
    chat = None
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path="/usr/bin/chromium")
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        page.on("request", lambda req: continue_posts.append(urlsplit(req.url).path)
                if req.method == "POST" and urlsplit(req.url).path.endswith("/continue") else None)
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
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(REF))
            await page.get_by_test_id("user-ref-chip").wait_for()
            [uploaded] = await shared.canvas_images(page)
            assert sha256(await get_png(page, uploaded)).hexdigest() == REF_SHA
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            send = await sent.value
            assert send.ok and [r["id"] for r in send.request.post_data_json["refs"]] == [uploaded["id"]]
            chat = urlsplit(send.url).path.split("/")[-2]

            dock = await shared.wait_dock(page, timeout=20000)
            snap = await shared.read_page(dock)
            assert snap["block_count"] == 3 and snap["prompts"] == STEMS
            assert snap["selected"] == [0, 0, 0] and all(snap["placeholders"])
            assert [labels[0] for labels in snap["labels"]] == LABELS
            assert not await dock.locator(".ca-q__rec").count()
            editable = dock.locator(".ca-q__block input.ca-q__input")
            assert await editable.count() == 3
            snap["editable"] = [await editable.nth(i).is_editable() for i in range(3)]
            assert snap["editable"] == [True, True, True]
            assert not mock_ws["quotes"] and not mock_ws["uploads"] and not mock_ws["submits"]
            evidence["question"] = snap
            await dock.screenshot(path=str(OUT / "01-three-editable-questions.png"))
            for i in range(3):
                await shared.select_on_block(dock, i, 0)
            question_body = dock.get_by_test_id("question-body")
            submit = dock.locator(".ca-q__submit")
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as answer:
                for _ in range(6):
                    if not await submit.count():
                        break
                    if await question_body.count():
                        await question_body.evaluate("el => { el.scrollTop = el.scrollHeight }")
                    await submit.click(timeout=2500)
                    if await shared._wait(lambda: any(b.get("kind") == "question" and b.get("status") == "answered"
                                                      for b in shared.block_list(chat)), timeout=0.5):
                        break
            answered = await answer.value
            assert answered.status == 202
            evidence["answer"] = answered.request.post_data_json

            card = await shared.wait_card(page, chat)
            [quote] = shared.pending_quote(chat)
            assert len(quote["lines"]) == 1 and TITLE in quote["lines"][0]["text"]
            assert not mock_ws["submits"]
            evidence["quote"] = quote
            await card.screenshot(path=str(OUT / "02-one-quote.png"))
            evidence["start"] = await shared.confirm(page, card, quote["ask_id"])
            assert await shared._wait(lambda: terminals, timeout=35)
            [terminal] = terminals
            assert terminal["status"] == "done" and terminal["run"]["stop"]["code"] == "done", terminal
            self_check = terminal["self_check"]
            assert self_check["self_check"] == "pass"
            assert [self_check[key] for key in ("expected", "generated", "placed", "missing")] == [1, 1, 1, 0]
            assert script.issued == ["skill", "ask_user", "quote_plan", "generate_image", "wait_generation"]
            assert script.waited and script.waited["placed"] and script.waited["generation_succeeded"]
            [(chosen, body)] = mock_ws["submits"]
            assert chosen == MODEL and body["aspect_ratio"] == "3:4" and body["resolution"] == "2k"
            [ref_used] = body["images"]
            assert len(mock_ws["uploads"]) == 1 and mock_ws["uploads"][ref_used]["sha256"] == REF_SHA
            assert mock_ws["outputs"]["task1"]["sha256"] == RAW_SHA
            assert not blocked and not continue_posts and not shared.pending_quote(chat)
            images = await shared.canvas_images(page)
            assert len(images) == 2 and uploaded["id"] in {image["id"] for image in images}
            [placed] = [image for image in images if image["id"] in script.waited["shapes"]]
            delivered = await get_png(page, placed)
            with Image.open(BytesIO(delivered)) as png:
                assert png.format == "PNG"
                actual = list(png.size)
            assert actual == list(placed["pixels"])
            original = RAW.read_bytes()
            assert sha256(original).hexdigest() == RAW_SHA
            with Image.open(BytesIO(original)) as raw:
                original_pixels = list(raw.size)
            assert actual == original_pixels == [1664, 2224], actual
            assert delivered == original
            evidence["delivery"] = {"shape_id": placed["id"], "source_pixels": original_pixels,
                                    "pixels": actual, "sha256": sha256(delivered).hexdigest(),
                                    "same_as_archive": delivered == original, "resized": actual != original_pixels}
            (OUT / "delivered.png").write_bytes(delivered)
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(OUT / "03-native-placement.png"))
            evidence["passed"] = True
        finally:
            evidence.update(terminal=terminals, mock=mock_ws, planner_requests=requests, script=script.issued,
                            returned_receipt=script.waited, rejected_external_requests=blocked, continue_posts=continue_posts)
            shared.save("evidence.json", evidence)
            if not evidence.get("passed"):
                await page.screenshot(path=str(OUT / "diagnostic.png"), timeout=5000)
                if chat:
                    bot_asks.cancel_chat_asks(chat)
            await browser.close()
