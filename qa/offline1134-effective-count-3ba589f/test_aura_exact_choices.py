"""AURA·K same-brief Chromium replay with local mock WaveSpeed and scripted model."""

import io
import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.async_api import async_playwright

from ask_card_pages import inspect_scroll_card, wait_dock
from test_a_class_fullapp_e2e_911 import (
    _all_ids, _bind_open_project, _canvas_images, _calls, _last_tool_json, _messages_text,
    _reply, _wait, built_dist, local_agent, no_paid_keys,
)
from test_e2e_comment_edit import app_url, mock_ws
from test_e2e_fullapp_982 import _add_flare_models
from test_ppt_visual_911 import AURA_BRIEF
from test_skill_e2e_portrait_studio import ws_forward


ROOT = Path(__file__).resolve().parent
OUT = ROOT
SKILL = "ppt-visual"
MODEL = "openai/gpt-image-2.6-flare/text-to-image"
PROMPT = (
    "16:9 projection-grade AURA·K launch presentation cover; editorial grid with generous margins. "
    "Neo Editorial Studio direction; midnight navy, restrained cobalt edge light. "
    "Acoustic product plus accurate wording “AURA·K” and “新品发布会”. "
    "One cover only. Placeholder specifications belong only to a later comparison page."
)
CARD = [
    ("style", "AURA·K 封面倾向哪种视觉风格？", ["科技极简", "杂志编辑感", "舞台发布感"]),
    ("palette", "封面用什么配色基调？", ["象牙白 + 钴蓝", "午夜深蓝 + 钴蓝", "国际克莱因蓝 + 白"]),
    ("pages", "整套页数与首张版式重点是什么？", ["4–6 页，主体与短标题", "6–8 页，产品细节优先", "8–10 页，强调活动标题"]),
    ("data", "对比页的数据从哪里来？", ["我用合理占位参数", "稍后提供真实数据", "先搭无数字的框架"]),
]


STYLE = "Neo Editorial Studio"
PAGES = "仅先出 1 张 16:9 封面主视觉定调，其余页暂不出图"
ANSWERS = {
    "style": {"selected": [], "other_text": STYLE},
    "palette": {"selected": ["1"]},
    "pages": {"selected": [], "other_text": PAGES},
    "data": {"selected": ["0"]},
}


def calibration_png():
    """A deliberately synthetic size-and-crop target, with no visual-quality signal."""
    image = Image.new("RGB", (2304, 1300), (17, 23, 42))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 2303, 1299), outline=(249, 196, 90), width=28)
    draw.line((0, 0, 2303, 1299), fill=(58, 119, 233), width=6)
    draw.line((0, 1299, 2303, 0), fill=(58, 119, 233), width=6)
    draw.rectangle((878, 478, 1426, 822), outline=(239, 242, 245), width=13)
    draw.text((1098, 636), "OFFLINE MOCK", fill=(239, 242, 245))
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


async def test_aura_ppt_cover_replay(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    from ComfyArt.api import bot_turns, mcp_commands
    import test_e2e_comment_edit as fixture

    _add_flare_models(monkeypatch)
    monkeypatch.setattr(fixture, "RESULT", calibration_png())
    mock_ws["price"][MODEL] = 0.09
    _, state = local_agent
    image_args = {"skill": SKILL, "prompt": PROMPT, "ratio": "3:4", "count": 3}
    flow = []
    done_events = []
    broadcast = bot_turns.broadcast

    def observe_done(event, payload):
        if event == "turn_done":
            done_events.append(payload.copy())
        return broadcast(event, payload)

    monkeypatch.setattr(bot_turns, "broadcast", observe_done)
    template_rules = (
        "one round only, nothing preselected", "never mark an option recommended",
        "When the brief includes a comparison page", "short title plus subtitle rendered accurately",
    )
    offsets = set()

    def respond(messages, index):
        if index == 0:
            return _calls(("skill", {"action": "read", "name": SKILL}))
        if not flow:
            transcript = _messages_text(messages)
            missing = [rule for rule in template_rules if rule not in transcript]
            offset = (_last_tool_json(messages, "next_offset") or {}).get("next_offset")
            if missing and offset and offset not in offsets:
                offsets.add(offset)
                return _calls(("skill", {"action": "read", "name": SKILL, "offset": offset}))
            assert not missing, missing
            flow.append("ask_user")
            questions = []
            for key, question, labels in CARD:
                options = [
                    {"id": str(i), "label": label + ("（推荐）" if i == 0 else ""), "recommended": i == 0}
                    for i, label in enumerate(labels)
                ]
                questions.append({"id": key, "prompt": question, "allow_other": False, "page": 1,
                                  "defaults": ["0"], "preselect": True, "options": options})
            return _calls(("ask_user", {"questions": questions, "page_count": len(CARD)}))
        if flow[-1] == "ask_user":
            answer = _last_tool_json(messages, "answers")
            assert answer and answer["answers"] == ANSWERS, answer
            flow.append("quote_plan")
            return _calls(("quote_plan", {"steps": [{"text": "AURA·K 发布会封面（16:9）",
                                                     "tool": "generate_image", "arguments": image_args}]}))
        if flow[-1] == "quote_plan":
            flow.append("generate_image")
            return _calls(("generate_image", image_args))
        if flow[-1] == "generate_image":
            flow.append("wait_generation")
            ids = _all_ids(messages)
            assert len(ids) == 1, ids
            return _calls(("wait_generation", {"ids": ids}))
        if flow[-1] == "wait_generation":
            state["llm_calls_at_first_completion"] = state["n"]
            flow.append("done")
            return _reply("已完成一张 AURA·K 发布会封面。")
        flow.append("self_check_followup")
        return _reply("画布上已有一张封面。")

    state["respond"] = respond
    OUT.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: ws_forward.append(ws))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
            await page.goto(app_url)
            await page.get_by_test_id("rail-skills").click()
            skill_card = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await skill_card.scroll_into_view_if_needed()
            await skill_card.hover()
            await skill_card.get_by_test_id("skills-card-try").click()
            chip = page.get_by_test_id("composer-skill-chip")
            await chip.wait_for(timeout=20000)
            assert "高级感 PPT 视觉" in await chip.inner_text()
            assert await page.get_by_test_id("skill-run-dialog").count() == 0
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
            await _bind_open_project(page)
            monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))
            network = []
            def capture(response):
                if response.request.method == "POST" and re.search(
                    r"/bot/chats/[^/]+/send$|/asks/[^/]+/answer$|/wavespeed/run$|/mcp_command_result$",
                    response.url
                ):
                    network.append({
                        "path": response.url, "status": response.status,
                        "body": response.request.post_data_json,
                    })

            page.on("response", capture)
            composer = page.locator(".ca-composer__input")
            await composer.fill(AURA_BRIEF)
            async with page.expect_response(lambda res: res.request.method == "POST" and res.url.endswith("/send")) as sent:
                await composer.press("Enter")
            sent = await sent.value
            assert sent.status == 200 and sent.request.post_data_json["text"] == AURA_BRIEF
            assert sent.request.post_data_json["refs"] == []


            question = await wait_dock(page, timeout=20000)
            snapshot = await inspect_scroll_card(page, n_questions=len(CARD))
            assert snapshot["selected"] == [0] * len(CARD), snapshot
            assert snapshot["prompts"] == [entry[1] for entry in CARD], snapshot
            assert snapshot["labels"] == [entry[2] for entry in CARD], snapshot
            assert all(snapshot["placeholders"]), snapshot
            assert await question.locator(".ca-q__rec").count() == 0
            assert not mock_ws["quotes"] and not mock_ws["submits"]
            await question.screenshot(path=str(OUT / "question.png"))
            blocks = question.locator(".ca-q__block")
            await blocks.nth(0).locator("input.ca-q__input").fill(STYLE)
            await blocks.nth(1).get_by_text("午夜深蓝 + 钴蓝", exact=True).click()
            await page.mouse.move(2, 2)
            await question.screenshot(path=str(OUT / "answers-style-palette.png"))
            await blocks.nth(2).locator("input.ca-q__input").fill(PAGES)
            await blocks.nth(3).get_by_text("我用合理占位参数", exact=True).click()
            await question.get_by_test_id("question-body").evaluate("el => el.scrollTop = el.scrollHeight")
            await page.mouse.move(2, 2)
            await question.screenshot(path=str(OUT / "answers-pages-data.png"))
            assert not mock_ws["quotes"] and not mock_ws["submits"]
            async with page.expect_response(lambda res: res.request.method == "POST" and res.url.endswith("/answer")) as answered:
                await question.get_by_role("button", name=re.compile("提交")).click()
            answered = await answered.value
            assert answered.status == 202 and answered.request.post_data_json["answers"] == ANSWERS
            print("ACTUAL BROWSER CHOICES", answered.request.post_data_json, flush=True)

            quote = page.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=20000)
            quote_text = await quote.inner_text()
            assert quote_text.count("AURA·K 发布会封面（16:9）") == 1, quote_text
            assert "9 积分" in quote_text, quote_text
            assert not mock_ws["submits"]
            preconfirm = {"provider_quotes": len(mock_ws["quotes"]), "provider_submissions": len(mock_ws["submits"])}
            print("PRE-CONFIRM", preconfirm, flush=True)
            await quote.screenshot(path=str(OUT / "quote.png"))
            async with page.expect_response(lambda res: res.request.method == "POST" and res.url.endswith("/answer")) as start:
                await quote.get_by_test_id("chat-inline-confirm-ok").click()
            assert (await start.value).status == 202
            await _wait(lambda: state["wait"], timeout=25.0)
            assert len(mock_ws["submits"]) == 1, mock_ws["submits"]
            model, payload = mock_ws["submits"][0]
            assert model == MODEL, (model, payload)
            assert payload.get("aspect_ratio") == "16:9" and payload.get("resolution") == "2k", payload
            assert not {"width", "height", "size"} & payload.keys(), payload
            [normalized] = [args for name, args in state["mcp"] if name == "generate_image"]
            keys = ("width", "height", "ratio", "count")
            assert tuple(normalized[k] for k in keys) == (2048, 1152, "16:9", 1), normalized
            assert await _wait(lambda: done_events, timeout=20), done_events
            assert len(done_events) == 1 and done_events[0]["status"] == "done", done_events
            assert done_events[0]["run"]["stop"]["code"] == "done" and not done_events[0]["error"], done_events
            check = done_events[0]["self_check"]
            assert (check["expected"], check["generated"], check["placed"], check["missing"]) == (1, 1, 1, 0), check
            assert state["n"] == state["llm_calls_at_first_completion"], state["n"]
            approved = _last_tool_json(state["messages"], "approved_units_by_tool")
            assert approved and approved["approved_units_by_tool"] == {"generate_image": 1}, approved
            await page.get_by_text("已完成一张 AURA·K 发布会封面。", exact=True).wait_for(timeout=10000)
            visible_text = await page.locator("body").inner_text()
            assert "目标核对未通过" not in visible_text and "尚未全部交付" not in visible_text, visible_text
            [shape] = await _canvas_images(state["chat"])
            assert shape.get("pixels") == "2048x1152", shape
            assert flow == ["ask_user", "quote_plan", "generate_image", "wait_generation", "done"], flow
            assert len(mock_ws["submits"]) == 1, mock_ws["submits"]
            await page.screenshot(path=str(OUT / "mock-canvas.png"))

            evidence = {"tested_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                        "mock_only": True, "brief": AURA_BRIEF, "plaza_entry": "composer", "question": snapshot,
                        "tested_source_tree": subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], text=True).strip(),
                        "dist_reused_from": "d146b0dbbbc9ae87cce3e7a3fcc5eeeba3024797",
                        "revision_dist": subprocess.check_output(["git", "rev-parse", "HEAD:dist"], text=True).strip(),
                        "lovart_choices_source": "https://github.com/ganjmeng/ComfyArt/blob/e1f0cf2da4a2a20b1c39046210e1a018fa103776/911/lovart-ai/ppt-visual/notes.txt",
                        "matched_choices": ANSWERS, "actual_answer_post": answered.request.post_data_json,
                        "send_post": sent.request.post_data_json, "browser_network": network,
                        "quote": quote_text, "preconfirm": preconfirm, "start_status": (await start.value).status, "flow": flow,
                        "turn_done": done_events[0], "completed_ui_text": visible_text,
                        "llm_calls_at_first_completion": state["llm_calls_at_first_completion"],
                        "llm_calls_total": state["n"], "proposed_arguments": image_args, "approved_quote_result": approved,
                        "provider_model": model, "provider_post": payload,
                        "normalized_mcp": {key: normalized[key] for key in keys},
                        "mock_source_pixels": [2304, 1300], "canvas_pixels": shape["pixels"],
                        "mock_submissions": len(mock_ws["submits"]), "actual_provider_calls": 0, "actual_external_spend_usd": 0}
            print("FINAL", payload, shape["pixels"], flush=True)
            (OUT / "evidence.json").write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n")
        finally:
            await browser.close()
