"""Exercise the real model-switch and quote cards against loopback-only supplier fixtures."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from aiohttp import web
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import bot_turns
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _last_tool_json, _reply, _wait, local_agent, ws_forward
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url

SEEDREAM = "bytedance/seedream-v5.0-pro"
FLARE = "openai/gpt-image-2.6-flare/text-to-image"
BRIEF = os.environ.get("FALLBACK_BRIEF") or "请先报价，画老渔夫的写实摄影肖像。"
ARGS = {"prompt": "Photorealistic portrait of an old fisherman", "count": 1, "ratio": "1:1", "refs": []}


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({model: host.FIXTURE[model] for model in (SEEDREAM, FLARE)})
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    image = Image.new("RGB", (1024, 1024), "#14243a")
    ImageDraw.Draw(image).text((80, 80), "LOCAL TRANSPORT FIXTURE - NO PROVIDER IMAGE", fill="white")
    buf = BytesIO()
    image.save(buf, format="PNG")
    png = buf.getvalue()
    monkeypatch.setattr(host, "RESULT", png)
    real_handle = web.Application._handle
    actions, fallback_attempts, timeline = [], [], []

    async def intercept(server, request):
        if request.method == "POST" and request.path.endswith("/answer"):
            selected = (await request.json())["selected"]
            actions.append(selected)
            timeline.append({"ui_answer": selected})
        if request.method == "GET" and request.path == "/api/v3/predictions/task1/result":
            timeline.append({"provider_result": "seedream_model_offline"})
            return web.json_response({"code": 200, "data": {"id": "task1", "status": "failed",
                                      "outputs": [], "error": "model is unavailable"}})
        if request.method == "POST" and request.path == f"/api/v3/{FLARE}":
            fallback_attempts.append({"after_answers": list(actions)})
            if actions != [["start"], ["yes"], ["start"]]:
                timeline.append({"loopback_guard": "unapproved_flare_attempt"})
                return web.json_response({"code": 403, "message": "fixture refused pre-approval submit"}, status=403)
            timeline.append({"provider_submit": "flare"})
        if request.method == "POST" and request.path == f"/api/v3/{SEEDREAM}":
            timeline.append({"provider_submit": "seedream"})
        return await real_handle(server, request)

    monkeypatch.setattr(web.Application, "_handle", intercept)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"].update({SEEDREAM: 0.09, FLARE: 0.17})
        state.update(actions=actions, fallback_attempts=fallback_attempts, timeline=timeline, result_png=png)
        yield state


@pytest.mark.parametrize("decision", ["start", "cancel", "cap-one"])
async def test_model_switch_has_separate_native_quote(app_url, mock_ws, local_agent, ws_forward, monkeypatch, decision):
    out = Path(os.environ["FALLBACK_QUOTE_OUT"]) / decision
    out.mkdir(parents=True)
    provider, state = local_agent
    commits = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    terminal, canvas_calls = [], []
    broadcast = bot_turns.broadcast
    store = SqliteRunStore()

    def terminal_receipt(event, payload):
        if event == "turn_done":
            terminal.append(payload)
        return broadcast(event, payload)

    def respond(messages, index):
        if index == 0:
            result = _calls(("quote_plan", {"require_confirmation": True, "steps":[{
                "tool": "generate_image", "text": "写实摄影肖像", "arguments": ARGS}]}))
        elif index == 1:
            result = _calls(("generate_image", ARGS))
        elif index == 2:
            result = _calls(("wait_generation", {"ids": _last_tool_json(messages, "ids")["ids"], "timeout_s": 15}))
        elif index == 3 and mock_ws["actions"] == [["start"], ["yes"], ["start"]]:
            result = _calls(("wait_generation", {"ids": _last_tool_json(messages, "ids")["ids"], "timeout_s": 15}))
        else:
            return _reply("替代模型回合已结束。")
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"native-fallback-{index}"
        return result

    state["respond"] = respond
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_threshold", LocalLlmProvider._threshold.__get__(provider))
    monkeypatch.setattr(bot_turns, "broadcast", terminal_receipt)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                            service_workers="block", accept_downloads=True)
        page = await context.new_page()
        page.on("request", lambda request: canvas_calls.append(request.post_data_json.get("inputs", {}).get("model"))
                if request.method == "POST" and urlsplit(request.url).path.endswith("/wavespeed/run") else None)
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        images = page.locator('.tl-shape[data-shape-type="image"]')
        try:
            await page.goto(app_url + f"?project=fall-quote-{decision}&new=1")
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            await _bind_open_project(page)
            assert provider._threshold() == 0.50
            composer = page.locator(".ca-composer__input")
            brief = "请先报价，画一张老渔夫的写实摄影肖像。" if decision == "cap-one" else BRIEF
            await composer.fill(brief)
            await composer.press("Enter")
            main_card = page.get_by_test_id("chat-inline-planquote").filter(has_text="9 积分")
            await expect(main_card).to_be_visible(timeout=12000)
            await expect(main_card).to_contain_text(re.compile("Seedream", re.I))
            assert not mock_ws["submits"]
            await page.screenshot(path=out / "01-seedream-9-credit.png", animations="disabled")

            async def answer(click, selected):
                async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as result:
                    await click()
                response = await result.value
                assert response.status == 202 and response.request.post_data_json["selected"] == [selected]
                return response.status

            await answer(main_card.get_by_test_id("chat-inline-confirm-ok").click, "start")
            switch = page.get_by_role("button", name=re.compile("换备用模型"))
            if decision == "cap-one":
                assert await _wait(lambda: terminal, timeout=20)
                await expect(page.get_by_text(re.compile("再提交会超出本轮费用规则"))).to_be_visible()
                assert await switch.count() == 0
                assert not mock_ws["fallback_attempts"] and [model for model, _ in mock_ws["submits"]] == [SEEDREAM]
                assert not any(item["model_id"] == FLARE for item in mock_ws["quotes"])
                await expect(images).to_have_count(0)
                await page.screenshot(path=out / "02-cap-blocks-fallback.png", animations="disabled")
                (out / "receipt.json").write_text(json.dumps({"pins": commits, "decision": decision,
                    "explicit_user_count": 1, "primary_credits": 9, "primary_accepted_then_failed": True,
                    "backup_quotes": 0, "backup_attempts": 0, "terminal": terminal[-1].get("status"),
                    "timeline": mock_ws["timeline"], "external_cost_usd": "0"}, ensure_ascii=False, indent=2) + "\n")
                return
            await expect(switch).to_be_visible(timeout=18000)
            assert [model for model, _ in mock_ws["submits"]] == [SEEDREAM]
            assert not mock_ws["fallback_attempts"]
            await page.screenshot(path=out / "02-native-switch-option.png", animations="disabled")
            await switch.click()
            await answer(page.locator(".ca-q").filter(has=switch).locator(".ca-q__submit").click, "yes")

            fallback_card = page.get_by_test_id("chat-inline-planquote").filter(has_text="17 积分")
            assert not await _wait(lambda: mock_ws["fallback_attempts"], timeout=0.25)
            await expect(fallback_card).to_be_visible(timeout=7000)
            await expect(fallback_card).to_contain_text(re.compile("Flare", re.I))
            card_text = await fallback_card.inner_text()
            await page.screenshot(path=out / "03-flare-17-before-answer.png", animations="disabled")
            assert not mock_ws["fallback_attempts"] and [m for m, _ in mock_ws["submits"]] == [SEEDREAM]
            quote_models = [quote["model_id"] for quote in mock_ws["quotes"]]
            assert quote_models[0] == SEEDREAM and quote_models[-1] == FLARE
            control = "ok" if decision == "start" else "cancel"
            code = await answer(fallback_card.get_by_test_id(f"chat-inline-confirm-{control}").click, decision)
            assert await _wait(lambda: terminal, timeout=25)
            expected_models = [SEEDREAM, FLARE] if decision == "start" else [SEEDREAM]
            assert [model for model, _ in mock_ws["submits"]] == expected_models
            assert len(mock_ws["fallback_attempts"]) == (1 if decision == "start" else 0)
            await expect(images).to_have_count(1 if decision == "start" else 0)
            png_sha = None
            if decision == "start":
                src = await images.locator("img").get_attribute("src")
                raw = await page.request.get(urljoin(page.url, src))
                assert raw.ok and await raw.body() == mock_ws["result_png"]
                png_sha = sha256(await raw.body()).hexdigest()
            await page.screenshot(path=out / "04-native-terminal.png", animations="disabled")
            (out / "receipt.json").write_text(json.dumps({"pins": commits, "decision": decision,
                "default_threshold_credits": 50, "primary_credits": 9, "backup_credits": 17,
                "quote_models": quote_models, "fallback_card_text": card_text,
                "providers_submitted": expected_models, "backup_submits_before_price_answer": 0,
                "backup_submit_count_after_answer": len(mock_ws["fallback_attempts"]),
                "backup_quote_answer_http": code, "mock_canvas_png_sha256": png_sha,
                "timeline": mock_ws["timeline"], "terminal": terminal[-1].get("status"),
                "canvas_provider_calls": canvas_calls, "external_generation": 0, "external_cost_usd": "0"},
                ensure_ascii=False, indent=2) + "\n")
        except Exception:
            await page.screenshot(path=out / "observed-failure.png", animations="disabled")
            (out / "diagnostic.json").write_text(json.dumps({"pins": commits, "decision": decision,
                "quote_models": [item.get("model_id") for item in mock_ws["quotes"]],
                "submits": [model for model, _ in mock_ws["submits"]], "timeline": mock_ws["timeline"],
                "fallback_attempts": mock_ws["fallback_attempts"], "canvas_calls": canvas_calls,
                "terminal_status": [item.get("status") for item in terminal],
                "page": (await page.locator("body").inner_text())[-4000:]}, ensure_ascii=False, indent=2) + "\n")
            raise
        finally:
            await browser.close()
