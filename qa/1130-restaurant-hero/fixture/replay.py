"""Replay the historical #40 SOLA Hearth hero through the real browser."""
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
ARCHIVE = Path(os.environ["INTERIOR_ARCHIVE"])
PIN = json.loads(os.environ["INTERIOR_REPLAY_PIN"])
BUDGET = os.environ["INTERIOR_REPLAY_MODE"] == "budget"
SKILL = "restaurant-website"
HISTORICAL_HEAD = "60baabb35b93aa3b81d4fe3eedf6f5ab86b26ff5"
RAW = ARCHIVE / "ws_b7ac32535bb1_0.png"
RAW_SHA = "d934e7320f10ecd628fdf99ab32ca3887d601ddc8bf597f2554948ef7ecc1309"
MODEL = "openai/gpt-image-2.6-flare/text-to-image"
CHAT = (ARCHIVE / "chat-text.txt").read_text()
BRIEF = CHAT.splitlines()[2]
ALL_STEMS = re.findall(r"^问: (.+)$", CHAT, flags=re.M)
ALL_LABELS = re.findall(r"^答: (.+)$", CHAT, flags=re.M)
STEMS = (ALL_STEMS[:4], ALL_STEMS[4:])
LABELS = (ALL_LABELS[:4], ALL_LABELS[4:])
FROZEN_DONE = next(line for line in CHAT.splitlines() if line.startswith("已生成完成："))
EXPECTED_DONE = FROZEN_DONE.replace("2048×1152", "2560×1440").replace(MODEL, "GPT Image 2.6 Flare")
CARDS = [json.loads((ARCHIVE / f"turn{step}-card.json").read_text()) for step in (1, 2)]
FIELDS = (["focus", "mood", "hero_content", "headline_language"], ["booking_detail", "seasonal_menu"])
BANDS = ([(0, 4), (4, 8), (8, 13), (13, 16)], [(0, 3), (3, 6)])
TITLE = "SOLA Hearth 官网首屏主视觉（16:9，炭火暗调·炭烤海鲜）"
# The original vendor prompt was not archived. Reconstruct only its confirmed scope.
PROMPT = ("Create a single editorial 16:9 restaurant hero photograph for SOLA Hearth, "
          "a modern Mediterranean wood-fired bistro on Shanghai Anfu Road. Chargrilled whole "
          "fish and prawns are the focus, with sourdough bread and natural wine in the background. "
          "Dark charcoal tones, warm ember light, upscale restraint, and negative space for a later "
          "Chinese heading and reservation button. This delivery is only the hero picture.")


def frozen_questions(stage):
    card = CARDS[stage]
    assert card["preselected"] == [] and card["otherInputs"] == len(STEMS[stage]) == len(LABELS[stage])
    assert all(stem in card["text"] for stem in STEMS[stage])
    result = []
    for field, stem, label, (start, end) in zip(FIELDS[stage], STEMS[stage], LABELS[stage], BANDS[stage], strict=True):
        options = []
        for row in card["options"][start:end]:
            oid, name, description = row["text"].split("\n", 2)
            options.append({"id": oid, "label": name, "description": description})
        assert options[0]["label"] == label
        result.append({"id": field, "prompt": stem, "options": options, "allow_other": True,
                       **({"multi_select": True, "max_selections": len(options)} if field == "hero_content" else {})})
    return result


class Restaurant:
    def __init__(self):
        self.phase = "skill"
        self.waited = None
        self.issued = []

    def call(self, tool, args, phase):
        self.phase = phase
        self.issued.append(tool)
        reply = shared._calls((tool, args))
        reply["choices"][0]["message"]["tool_calls"][0]["id"] = f"restaurant-{len(self.issued)}"
        return reply

    def respond(self, messages):
        if self.phase == "skill":
            assert BRIEF in shared._messages_text(messages)
            assert not list(_attached(messages))
            return self.call("skill", {"action": "read", "name": SKILL}, "ask_first")
        if self.phase == "ask_first":
            return self.call("ask_user", {"questions": frozen_questions(0), "page_count": 1}, "ask_second")
        if self.phase == "ask_second":
            self.check_answer(messages, 0)
            return self.call("ask_user", {"questions": frozen_questions(1), "page_count": 1}, "quote")
        args = {"skill": SKILL, "count": 1, "ratio": "16:9", "prompt": PROMPT}
        if self.phase == "quote":
            self.check_answer(messages, 1)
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
        return shared._reply(FROZEN_DONE)

    def check_answer(self, messages, stage):
        answer = shared._last_tool_json(messages, "answers")["answers"]
        assert {key: item["selected"] for key, item in answer.items()} == {key: ["A"] for key in FIELDS[stage]}


@pytest.fixture(autouse=True)
def archived_media(monkeypatch):
    original = RAW.read_bytes()
    assert sha256(original).hexdigest() == RAW_SHA
    _add_flare_models(monkeypatch)
    monkeypatch.setattr(shared, "Script", Restaurant, raising=False)

    def result(model, body):
        if (model != MODEL or body.get("aspect_ratio") != "16:9" or body.get("resolution") != "2k"
                or body.get("images") or body.get("image")):
            return None
        return original, {"role": "historical-restaurant-hero", "pixels": [2560, 1440], "ratio": "16:9"}

    monkeypatch.setattr(shared, "mounted_result", result, raising=False)


async def answer_frozen_round(page, chat, stage, mock_ws, evidence):
    dock = await shared.wait_dock(page, timeout=20000)
    await dock.get_by_text(STEMS[stage][0], exact=True).wait_for(timeout=20000)
    snap = await shared.read_page(dock)
    count = len(STEMS[stage])
    assert snap["block_count"] == count
    assert await dock.locator(".ca-q__prompt").evaluate_all("""els => els.map(el => {
      const copy = el.cloneNode(true); copy.querySelector('.ca-q__hint')?.remove(); return copy.textContent.trim();
    })""") == STEMS[stage]
    assert await dock.locator(".ca-q__prompt .ca-q__hint").count() == (1 if stage == 0 else 0)
    assert snap["selected"] == [0] * count and all(snap["placeholders"])
    assert [labels[0] for labels in snap["labels"]] == LABELS[stage]
    assert not await dock.locator(".ca-q__rec").count()
    editable = dock.locator(".ca-q__block input.ca-q__input")
    assert await editable.count() == count
    snap["editable"] = [await editable.nth(i).is_editable() for i in range(count)]
    assert snap["editable"] == [True] * count
    assert not mock_ws["quotes"] and not mock_ws["uploads"] and not mock_ws["submits"]
    evidence["rounds"].append({"question": snap})
    await dock.screenshot(path=str(OUT / f"01-{stage + 1}-native-questions.png"))
    body = dock.get_by_test_id("question-body")
    if stage == 0 and await body.count():
        await body.evaluate("el => { el.scrollTop = el.scrollHeight }")
        await dock.screenshot(path=str(OUT / "01-1b-first-card-scope.png"))
    for i in range(count):
        await shared.select_on_block(dock, i, 0)
    submit = dock.locator(".ca-q__submit")
    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as answer:
        for _ in range(6):
            if not await submit.count():
                break
            if await body.count():
                await body.evaluate("el => { el.scrollTop = el.scrollHeight }")
            await submit.click(timeout=2500)
            if await shared._wait(lambda: len([b for b in shared.block_list(chat)
                                               if b.get("kind") == "question" and b.get("status") == "answered"]) > stage,
                                  timeout=0.5):
                break
    answered = await answer.value
    assert answered.status == 202
    evidence["rounds"][stage]["answer"] = answered.request.post_data_json["answers"]


async def test_frozen_sola_hearth_hero(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == [
        PIN[key] for key in ("head", "tree", "dist")]
    script, requests, blocked = scripted_llm
    terminals, continue_posts, answer_posts = [], [], []
    broadcast = shared.bot_turns.broadcast

    def capture(event, payload):
        if event == "turn_done":
            terminals.append(payload.copy())
        broadcast(event, payload)

    monkeypatch.setattr(shared.bot_turns, "broadcast", capture)
    mock_ws["price"][MODEL] = 0.09
    shared.write_settings(**{"bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
                             "llm_mode": "official", "llm_provider": "deepseek", "agent-credits-usd": 2.0,
                             "agent-budget-loop": BUDGET, "memory-enabled": False, "proactive-memory": False,
                             "proactive-skills": False, "proactive-review": False})
    evidence = {"pins": PIN, "historical_head": HISTORICAL_HEAD, "brief": BRIEF, "selected_labels": LABELS,
                "historical_provider_png_sha256": RAW_SHA, "reconstructed_provider_prompt": PROMPT,
                "historical_provider_prompt_archived": False, "frozen_unscrubbed_completion": FROZEN_DONE,
                "run_budget": BUDGET, "rounds": []}
    chat = None
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=os.environ["INTERIOR_REPLAY_CHROMIUM"])
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def record_http(request):
            path = urlsplit(request.url).path
            if request.method == "POST" and path.endswith("/continue"):
                continue_posts.append(path)
            if request.method == "POST" and path.endswith("/answer"):
                answer_posts.append({"path": path, "body": request.post_data_json})

        page.on("request", record_http)
        try:
            await page.goto(local_app)
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            card_id = await tile.get_attribute("data-skill")
            await tile.get_by_test_id("skills-card-try").click()
            chip = page.get_by_test_id("composer-skill-chip")
            await chip.wait_for()
            evidence["entry"] = {"card_id": card_id, "chip_name": await chip.inner_text()}
            assert evidence["entry"]["card_id"] == SKILL
            assert "餐厅网站创建器" in evidence["entry"]["chip_name"], evidence["entry"]
            assert not await page.get_by_test_id("skill-run-dialog").count()
            await page.screenshot(path=str(OUT / "00-restaurant-chip.png"))
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
            assert await shared.canvas_images(page) == []
            assert not await page.get_by_test_id("user-ref-chip").count()
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            send = await sent.value
            assert send.ok and not send.request.post_data_json.get("refs")
            chat = urlsplit(send.url).path.split("/")[-2]

            for stage in range(2):
                await answer_frozen_round(page, chat, stage, mock_ws, evidence)

            card = await shared.wait_card(page, chat)
            [quote] = shared.pending_quote(chat)
            assert len(quote["lines"]) == 1 and TITLE in quote["lines"][0]["text"]
            assert not mock_ws["submits"] and len(answer_posts) == 2
            evidence["quote"] = quote
            await card.screenshot(path=str(OUT / "02-one-quote.png"))
            evidence["start"] = await shared.confirm(page, card, quote["ask_id"])
            assert await shared._wait(lambda: terminals, timeout=35)
            [terminal] = terminals
            assert terminal["status"] == "done", terminal
            if BUDGET:
                assert terminal["run"]["stop"]["code"] == "done", terminal
            assert script.issued == ["skill", "ask_user", "ask_user", "quote_plan", "generate_image", "wait_generation"]
            assert script.waited and script.waited["placed"] and script.waited["generation_succeeded"] and script.waited["delivered"] == 1
            [(chosen, body)] = mock_ws["submits"]
            assert chosen == MODEL and body["aspect_ratio"] == "16:9" and body["resolution"] == "2k"
            assert not mock_ws["uploads"] and not body.get("images") and not body.get("image")
            assert mock_ws["outputs"]["task1"]["sha256"] == RAW_SHA
            assert not blocked and not continue_posts and not shared.pending_quote(chat) and len(answer_posts) == 3
            [placed] = await shared.canvas_images(page)
            assert [placed["id"]] == script.waited["shapes"]
            response = await page.request.get(urljoin(page.url, placed["src"]))
            assert response.ok
            delivered = await response.body()
            with Image.open(BytesIO(delivered)) as png:
                assert png.format == "PNG"
                actual = list(png.size)
            assert actual == list(placed["pixels"]) == [2560, 1440]
            assert delivered == RAW.read_bytes() and sha256(delivered).hexdigest() == RAW_SHA
            evidence["delivery"] = {"shape_id": placed["id"], "pixels": actual,
                                    "sha256": sha256(delivered).hexdigest(), "same_as_archive": True}
            (OUT / "delivered.png").write_bytes(delivered)
            evidence["workflow_passed"] = True
            completion = page.get_by_text(re.compile(r"已生成完成[：:]\s*SOLA Hearth 官网首屏主视觉")).last
            await completion.wait_for(timeout=10000)
            evidence["visible_completion"] = await completion.inner_text()
            close_text = evidence["visible_completion"]
            expected_size = {"width": actual[0], "height": actual[1]}
            evidence["closing_checks"] = {"model_short_name": "GPT Image 2.6 Flare" in close_text and MODEL not in close_text,
                                          "actual_delivered_pixels": "2560×1440" in close_text and "2048×1152" not in close_text,
                                          "wait_receipt_delivered_size": script.waited.get("delivered_size"),
                                          "wait_receipt_matches_png": script.waited.get("delivered_size") == expected_size,
                                          "expected_text": EXPECTED_DONE}
            await completion.screenshot(path=str(OUT / "03-actual-completion.png"))
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(OUT / "04-native-placement.png"))
            assert evidence["closing_checks"]["model_short_name"], close_text
            assert (evidence["closing_checks"]["actual_delivered_pixels"]
                    and evidence["closing_checks"]["wait_receipt_matches_png"]), (
                f"Done and wait receipt must report {expected_size} from the same placed PNG. "
                f"Visible Done: {close_text}. Wait receipt delivered_size: {script.waited.get('delivered_size')!r}")
            evidence["passed"] = True
        finally:
            evidence.update(terminal=terminals, mock=mock_ws, planner_requests=requests, script=script.issued,
                            returned_receipt=script.waited, rejected_external_requests=blocked,
                            continue_posts=continue_posts, answer_posts=answer_posts)
            shared.save("evidence.json", evidence)
            if not evidence.get("workflow_passed"):
                await page.screenshot(path=str(OUT / "diagnostic.png"), timeout=5000)
                if chat:
                    bot_asks.cancel_chat_asks(chat)
            await browser.close()
