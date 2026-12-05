"""One real built-in /bot/send package, with a scripted LLM and loopback supplier."""
import asyncio
import json
import re
import subprocess
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright

from ComfyArt.api import chat_store, wavespeed
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
import test_e2e_comment_edit as app_fixture
from test_e2e_comment_edit import app_url
from test_a_class_fullapp_e2e_911 import (
    local_agent, ws_forward, _all_ids, _asks_in_chat, _calls, _cancel_asks,
    _last_tool_json, _bind_open_project, _reply, _submit_answer, _wait,
)
from test_product_packaging_quote_e2e_959 import _send_text
from test_wavespeed import _png
from component_animate import mock_ws

ROOT = Path(__file__).resolve().parent
WAN = "alibaba/wan-3.0/image-to-video"
STILL = "openai/gpt-image-2.6-flare/text-to-image"
BRIEF = "为原创香氛品牌「桐灯 TONG」制作竖版动态海报。标题「桐灯」，副题「一室暖光」。先确认构图与短循环。"
STILL_ARGS = {"prompt": "Centered fragrance bottle and warm mist; render 桐灯 and 一室暖光.", "ratio": "3:4", "count": 1}
VIDEO_ARGS = {"prompt": "Slow mist and reflection. Static camera; subtle text breathing.",
              "ratio": "3:4", "duration": 4, "loop": True, "generate_audio": False}
RESULT = "已把静帧与短循环放在画布上。"


def scripted(state):
    distinguish = lambda out: {**out, "choices": [
        {**item, "message": {**item["message"], "tool_calls": [
            {**call, "id": f"{state['n']}-{call['id']}"} for call in item["message"]["tool_calls"]
        ]}} for item in out["choices"]
    ]}

    def respond(messages, index):
        if index:
            print("LLM", index, str(messages[-1].get("content"))[:500], flush=True)
        if index == 0:
            return distinguish(_calls(("ask_user", {"questions": [{
                "id": "poster-style", "prompt": "构图与循环怎么定？", "allow_other": True,
                "options": [{"id": "A", "label": "中轴、3:4、4 秒静音"}, {"id": "B", "label": "偏轴、5 秒"}],
            }]})))
        if index == 1:
            return distinguish(_calls(("quote_plan", {"steps": [
                {"tool": "generate_image", "text": "海报静帧", "arguments": STILL_ARGS},
                {"tool": "animate_image", "text": "静音短循环", "source_step": 1, "arguments": VIDEO_ARGS},
            ]})))
        if index == 2:
            return distinguish(_calls(("generate_image", STILL_ARGS)))
        if index == 3:
            ids = _all_ids(messages)
            assert len(ids) == 1, messages[-2:]
            state["first_id"] = ids[0]
            return distinguish(_calls(("wait_generation", {"ids": ids})))
        if index == 4:
            wait = _last_tool_json(messages, "results")
            assert wait and len(wait["results"]) == 1 and wait["results"][0]["placed"]
            state["first_placed"] = wait["results"][0]["shapes"][0]
            return distinguish(_calls(("animate_image", {**VIDEO_ARGS, "id": state["first_placed"]})))
        if index == 5:
            ids = _all_ids(messages)
            assert len(ids) == 2, messages[-2:]
            return distinguish(_calls(("wait_generation", {"ids": [ids[-1]]})))
        return _reply(RESULT)

    return respond


async def test_animation_full_package(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    provider, state = local_agent
    state["respond"] = scripted(state)
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(app_fixture, "RESULT", _png(1536, 2048))
    monkeypatch.setattr(app_fixture, "MODELS", [*app_fixture.MODELS, app_fixture.FIXTURE[WAN], app_fixture.FIXTURE[STILL]])
    mock_ws["price"].update({WAN: 0.18, STILL: 0.12})

    async def clip(_request):
        return web.FileResponse(ROOT / "mock-silent-3-4.mp4")

    server = web.Application()
    server.router.add_get("/synthetic.mp4", clip)
    cdn = TestServer(server)
    await cdn.start_server()
    real_json = web.json_response

    def video_result(data, *args, **kwargs):
        content = data.get("data") if isinstance(data, dict) else None
        if isinstance(content, dict) and content.get("status") == "completed" and content.get("outputs"):
            task_id = content.get("id", "")
            model = mock_ws["submits"][int(task_id[4:]) - 1][0] if task_id.startswith("task") else ""
            if model == WAN:
                data = {**data, "data": {**content, "outputs": [str(cdn.make_url("/synthetic.mp4"))]}}
        return real_json(data, *args, **kwargs)

    monkeypatch.setattr(web, "json_response", video_result)
    responses = []
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            ctx = await browser.new_context(viewport={"width": 1440, "height": 900})
            await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await ctx.new_page()
            page.on("pageerror", lambda error: print("PAGE ERROR", error, flush=True))
            page.on("response", lambda r: print("HTTP", r.status, r.url, flush=True) if r.status >= 400 and "/assets/" in r.url else None)
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
            await page.goto(app_url + "?view=skills")
            wall = page.get_by_test_id("skills-wall")
            try:
                await wall.wait_for(timeout=6000)
            except Exception:
                await page.screenshot(path=str(ROOT / "navigation-diagnostic.png"))
                print(await page.locator("body").inner_text(), flush=True)
                raise
            tile = wall.locator('[data-testid="skills-wall-card"][data-skill="animated-poster"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            dlg = page.locator('[data-testid="skill-run-dialog"][data-skill="animated-poster"]')
            await page.wait_for_function("""() => new URL(location.href).searchParams.has('project')
                || Boolean(document.querySelector('[data-testid=skill-run-dialog]'))""", timeout=10000)
            if await dlg.count():
                await dlg.get_by_test_id("skill-run-go").click(timeout=5000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=8000)
            await _bind_open_project(page)
            await page.locator('.ca-composer [data-testid="composer-skill-chip"]').wait_for(timeout=10000)
            await page.wait_for_timeout(700)
            print("OPENED", page.url, flush=True)
            pending = []

            async def trace(response):
                return {"path": response.url, "status": response.status, "body": response.request.post_data_json}

            def capture(response):
                if response.request.method == "POST" and any(
                    route in response.url for route in ("/bot/send", "/asks/", "/wavespeed/run", "/mcp_command_result")
                ):
                    pending.append(asyncio.create_task(trace(response)))

            page.on("response", capture)
            await _send_text(page, BRIEF)
            print("SENT", flush=True)
            question = page.locator('[data-testid="question-dock"] .ca-q')
            await question.wait_for(timeout=20000)
            assert mock_ws["quotes"] == mock_ws["submits"] == []
            await question.screenshot(path=str(ROOT / "full-questions.png"))
            await _submit_answer(page)
            print("ANSWERED", flush=True)

            quote = page.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=20000)
            lines = await quote.locator(".ca-keys__row .ca-lib__name").all_inner_texts()
            assert len(lines) == 3 and "海报静帧" in lines[0] and "静音短循环" in lines[1], lines
            assert not mock_ws["submits"]
            prices = await quote.locator(".ca-keys__row .ca-panel__val").all_inner_texts()
            assert [re.sub(r"\D", "", price) for price in prices] == ["12", "18", "30"], prices
            quote_text = await quote.inner_text()
            assert "Flare" not in quote_text and "Wan" not in quote_text, quote_text
            await quote.screenshot(path=str(ROOT / "full-one-quote.png"))
            await quote.get_by_test_id("chat-inline-confirm-ok").click()
            print("STARTED", lines, flush=True)

            await page.get_by_text(RESULT, exact=True).wait_for(timeout=25000)
            await page.wait_for_function("""() => {
              const types = window.__caEditor.getCurrentPageShapes().map(s => s.type);
              return types.includes("image") && types.includes("video");
            }""", timeout=15000)
            await page.evaluate("() => { window.__caEditor.zoomToFit({ animation: {duration: 0} }); }")
            await page.screenshot(path=str(ROOT / "full-canvas.png"))
            assert [model for model, _ in mock_ws["submits"]] == [STILL, WAN], mock_ws["submits"]
            still, animation = [body for _, body in mock_ws["submits"]]
            assert animation["image"] == animation["last_image"]
            assert mock_ws["uploads"][animation["image"]]["data"] == _png(1536, 2048)
            assert {key: animation[key] for key in ("duration", "aspect_ratio", "generate_audio")} == {
                "duration": 4, "aspect_ratio": "3:4", "generate_audio": False,
            }
            aw = await _asks_in_chat(state["chat"])
            assert len(aw) == 2, aw
            responses = await asyncio.gather(*pending)
            asks_http = [event for event in responses if "/asks/" in event["path"]]
            assert len(asks_http) == 2 and all(event["status"] == 202 for event in asks_http), asks_http
            assert [event["body"]["selected"] for event in asks_http] == [["A"], ["start"]]
            assert [event["model_id"] for event in mock_ws["quotes"]] == [STILL, WAN, STILL, WAN]
            blocks = [b for m in chat_store.list_messages(state["chat"]) for b in (m.get("blocks") or [])]
            visible_surface = await page.locator("body").inner_text()
            model_names = ["GPT Image 2.6 Flare", "Wan 3.0"]
            model_labels = [label for label in model_names if label in visible_surface]
            (ROOT / "full-wire.json").write_text(json.dumps({
                "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                "dist_tree": subprocess.check_output(["git", "rev-parse", "HEAD:dist"], text=True).strip(),
                "quote_lines": lines, "quote_prices": prices, "quote_count": 1, "asks": aw, "browser_network": responses,
                "visible_model_labels": model_labels,
                "mock_provider_posts": mock_ws["submits"], "mock_price_posts": mock_ws["quotes"],
                "still_shape_used": state["first_placed"], "transcript_blocks": blocks,
                "completion": RESULT,
            }, ensure_ascii=False, indent=2, default=str) + "\n")
            assert model_labels == [], model_labels
            await browser.close()
    finally:
        (ROOT / "last-diagnostic.json").write_text(json.dumps({
            "state": state, "submits": mock_ws["submits"], "quotes": mock_ws["quotes"],
            "http_responses": responses,
        }, ensure_ascii=False, indent=2, default=str) + "\n")
        _cancel_asks(state.get("chat") or "")
        await cdn.close()
