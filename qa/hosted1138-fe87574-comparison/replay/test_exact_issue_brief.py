"""One real built-in /bot/send package, with a scripted LLM and loopback supplier."""
import asyncio
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright

from ComfyArt.api import chat_store, mcp, paid_guard, wavespeed
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
import test_e2e_comment_edit as app_fixture
from test_e2e_comment_edit import app_url
from test_a_class_fullapp_e2e_911 import (
    local_agent, ws_forward, _all_ids, _asks_in_chat, _calls, _cancel_asks,
    _last_tool_json, _bind_open_project, _reply,
)
from test_product_packaging_quote_e2e_959 import _send_text
from test_wavespeed import _png
from component_animate import mock_ws

FIXTURES = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("POSTER_ARTIFACTS", FIXTURES)).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
WAN = "alibaba/wan-3.0/image-to-video"
STILL = "openai/gpt-image-2.6-flare/text-to-image"
BRIEF = (
    "为原创香氛品牌「桐灯 TONG」做一张竖版动态海报：主视觉是一支玻璃香氛瓶，"
    "背后是缓慢飘动的暖色光雾，标题「桐灯」，副题「一室暖光」，用于小红书封面循环。"
    "请先和我确认构图层级、动效范围和画幅比例，先不要出图"
)
SECONDS = int(os.environ.get("POSTER_SECONDS", "4"))
assert SECONDS in {4, 6}
OTHER = ("同意 4 秒静音循环，不要推镜、不要品牌蓝、不指定字体。" if SECONDS == 4 else
         "不要加品牌蓝；字体不要写死某一款；其余同意 6 秒无缝循环静音 MP4 + 首帧静封")
QUESTIONS = [
    {
        "id": "composition", "prompt": "桐灯海报的标题、香氛瓶和副题，怎样排更合适？",
        "options": [
            {"id": "A", "label": "中轴仪式感：上方标题、正中央香氛瓶、下方副题"},
            {"id": "B", "label": "错位留白：瓶身偏右，标题与副题在左侧"},
        ],
        "allow_other": True, "preselect": False,
    },
    {
        "id": "motion", "prompt": f"用于小红书循环时，哪些细节可以动？可在其他项确认长度，建议 {SECONDS} 秒静音。",
        "options": [
            {"id": "A", "label": "暖雾缓慢飘移"},
            {"id": "B", "label": "玻璃瓶身反光微动"},
            {"id": "C", "label": "标题与副题轻微呼吸"},
            {"id": "D", "label": "增加自然的烛光闪烁"},
        ],
        "max_selections": 4, "allow_other": True, "preselect": False,
    },
    {
        "id": "ratio", "prompt": "桐灯封面使用哪种竖版画幅？",
        "options": [
            {"id": "A", "label": "3:4 小红书封面"},
            {"id": "B", "label": "4:5 更紧凑的竖版"},
        ],
        "allow_other": True, "preselect": False,
    },
]
if SECONDS == 6:
    QUESTIONS[0]["options"][0]["label"] = "中轴仪式版式"
    QUESTIONS[1]["options"] = [{"id": key, "label": label} for key, label in [
        ("A", "暖色光雾缓慢飘移"), ("B", "瓶身高光与反光流动"),
        ("C", "文字微光呼吸"), ("D", "缓慢推镜"),
    ]]
    QUESTIONS[2]["options"][0]["label"] = "3:4 竖版"
EXPECTED_ANSWERS = {
    "composition": {"selected": ["A"]},
    "motion": {"selected": ["A", "B", "C"], "other_text": OTHER},
    "ratio": {"selected": ["A"]},
}
SEND_ENDPOINT = re.compile(r"/bot/(?:chats/[^/?]+/)?send(?:\?|$)")
STILL_ARGS = {"prompt": "Centered fragrance bottle and warm mist; render 桐灯 and 一室暖光.", "ratio": "3:4", "count": 1}
VIDEO_ARGS = {"prompt": "Slow mist and reflection. Static camera; subtle text breathing.",
              "ratio": "3:4", "duration": SECONDS, "loop": True, "generate_audio": False}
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
            return distinguish(_calls(("ask_user", {"questions": QUESTIONS})))
        if index == 1:
            answered = json.loads(messages[-1]["content"])
            assert answered["answers"] == EXPECTED_ANSWERS, answered
            steps = [
                {"tool": "generate_image", "text": "海报静帧", "arguments": STILL_ARGS},
                {"tool": "animate_image", "text": "静音短循环", "source_step": 1, "arguments": VIDEO_ARGS},
            ]
            state["scripted_quote_steps"] = steps
            return distinguish(_calls(("quote_plan", {"steps": steps})))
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
            receipt = wait["results"][0]["placed_output"]
            state["first_placed"] = receipt["shape_id"]
            state["still_receipt"] = receipt
            assert state["first_placed"] == wait["results"][0]["shapes"][0]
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
    real_mcp = provider._mcp_call_tool
    tool_responses = []

    async def trace_mcp(session, endpoint, name, args):
        guard = paid_guard.TURNS.get(state["chat"])
        cap_before = {"cap": guard.cap, "user_count": guard.user_count, "used": dict(guard.used)} if guard else None
        text, images = await real_mcp(session, endpoint, name, args)
        tool_responses.append({"name": name, "result": text, "guard_before": cap_before})
        return text, images

    monkeypatch.setattr(provider, "_mcp_call_tool", trace_mcp)
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(app_fixture, "RESULT", _png(1536, 2048))
    monkeypatch.setattr(app_fixture, "MODELS", [*app_fixture.MODELS, app_fixture.FIXTURE[WAN], app_fixture.FIXTURE[STILL]])
    mock_ws["price"].update({WAN: 0.18, STILL: 0.12})

    async def clip(_request):
        return web.FileResponse(FIXTURES / ("mock-silent-3-4.mp4" if SECONDS == 4 else "mock-silent-6s-3-4.mp4"))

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
            assert not await dlg.count(), "skill should open its composer directly"
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=8000)
            await _bind_open_project(page)
            await page.locator('.ca-composer [data-testid="composer-skill-chip"]').wait_for(timeout=10000)
            await page.wait_for_timeout(700)
            print("OPENED", page.url, flush=True)

            async def trace(response):
                return {"path": response.url, "status": response.status, "body": response.request.post_data_json}

            def capture(response):
                if response.request.method == "POST" and (
                    SEND_ENDPOINT.search(response.url)
                    or any(route in response.url for route in ("/asks/", "/wavespeed/run", "/mcp_command_result"))
                ):
                    responses.append({"path": response.url, "status": response.status, "body": response.request.post_data_json})

            page.on("response", capture)
            async with page.expect_response(
                lambda response: response.request.method == "POST" and SEND_ENDPOINT.search(response.url)
            ) as send_response:
                await _send_text(page, BRIEF)
            send = await trace(await send_response.value)
            assert send["status"] == 200 and send["body"]["text"] == BRIEF and send["body"]["refs"] == [], send
            assert send["body"].get("skill") and not send["body"].get("preset"), send
            print("SENT EXACT LOCKED BRIEF", flush=True)
            question = page.locator('[data-testid="question-dock"] .ca-q')
            await question.wait_for(timeout=20000)
            assert await question.count() == 1
            assert await question.locator(".ca-q__opt[data-on], .ca-q__rec").count() == 0
            view = []
            for idx, (spec, name, chosen) in enumerate(zip(
                QUESTIONS, ("composition", "motion", "ratio"), ("A", "ABC", "A"), strict=True
            ), 1):
                block = question.locator(".ca-q__block").filter(has_text=spec["prompt"])
                if not await block.count():
                    await question.locator(".ca-q__submit").click()
                await block.wait_for(timeout=5000)
                await block.evaluate("(node) => node.scrollIntoView({block: 'nearest', behavior: 'instant'})")
                assert await block.locator(".ca-q__opt[data-on], .ca-q__rec").count() == 0
                other = block.locator(".ca-q__opt[data-other] input")
                assert await other.is_enabled() and await other.input_value() == ""
                letters = await block.locator(".ca-q__letter").all_inner_texts()
                assert len(letters) == len(spec["options"]) + 1
                artifact = f"0{idx}-question-{name}.png"
                await page.mouse.move(2, 2)
                await question.screenshot(path=str(ROOT / artifact))
                view.append({"question": spec["id"], "selected_on_entry": [], "letters": letters, "screenshot": artifact})
                for letter in chosen:
                    await block.locator("button.ca-q__opt").nth(ord(letter) - ord("A")).click()
                if name == "motion":
                    assert letters[-1] == "E", letters
                    await other.fill(OTHER)
                    assert await block.locator(".ca-q__opt[data-on] .ca-q__letter").all_inner_texts() == ["A", "B", "C", "E"]
                    await question.screenshot(path=str(ROOT / "04-motion-selected.png"))
                assert not mock_ws["quotes"] and not mock_ws["submits"]
                assert await page.get_by_test_id("chat-inline-planquote").count() == 0
            submit = question.locator(".ca-q__submit")
            assert "提交" in await submit.inner_text()
            await submit.click()
            print("ANSWERED ONE CARD", EXPECTED_ANSWERS, flush=True)

            quote = page.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=20000)
            lines = await quote.locator(".ca-keys__row .ca-lib__name").all_inner_texts()
            assert len(lines) == 3 and "海报静帧" in lines[0] and "静音短循环" in lines[1], lines
            assert await quote.count() == 1
            assert len(mock_ws["quotes"]) == 2 and not mock_ws["submits"]
            prices = await quote.locator(".ca-keys__row .ca-panel__val").all_inner_texts()
            assert [re.sub(r"\D", "", price) for price in prices] == ["12", "18", "30"], prices
            quote_text = await quote.inner_text()
            assert "Flare" not in quote_text and "Wan" not in quote_text, quote_text
            await quote.screenshot(path=str(ROOT / "full-one-quote.png"))
            await quote.get_by_test_id("chat-inline-confirm-ok").click()
            print("STARTED", lines, flush=True)

            stopped = page.get_by_text("已生成 1 张仍未完成，已停止", exact=False).first
            completed = page.get_by_text(RESULT, exact=True)
            await completed.or_(stopped).first.wait_for(timeout=25000)
            if await stopped.is_visible():
                await page.evaluate("() => { window.__caEditor.zoomToFit({ animation: {duration: 0} }); }")
                await page.screenshot(path=str(ROOT / "full-canvas-stopped.png"))
                still_receipt = state["still_receipt"]
                actual = [item for item in tool_responses if item["name"] == "animate_image"]
                assert [model for model, _ in mock_ws["submits"]] == [STILL], mock_ws["submits"]
                assert len(actual) == 1 and actual[0]["guard_before"] == {"cap": 1, "user_count": 1, "used": {"": 1}}, actual
                (ROOT / "full-wire-stopped.json").write_text(json.dumps({
                    "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                    "dist_tree": subprocess.check_output(["git", "rev-parse", "HEAD:dist"], text=True).strip(),
                    "brief_source": "https://github.com/ganjmeng/ComfyArt/issues/1138",
                    "exact_user_send": send, "requested_media_count": paid_guard.requested_count(BRIEF),
                    "question_steps": view, "question_answers": EXPECTED_ANSWERS,
                    "scripted_tool_quote": state["scripted_quote_steps"],
                    "quote_cards_shown": 1, "quote_lines": lines, "quote_prices": prices, "still_placement": still_receipt,
                    "browser_network": responses, "mock_provider_posts": mock_ws["submits"],
                    "mock_price_posts": mock_ws["quotes"], "tool_responses": tool_responses,
                    "supplier": "loopback mock", "external_spend_usd": 0,
                }, ensure_ascii=False, indent=2, default=str) + "\n")
                raise AssertionError("approved animation never submitted because the exact brief set the shared paid cap to 1")
            await page.wait_for_function("""() => {
              const types = window.__caEditor.getCurrentPageShapes().map(s => s.type);
              return types.includes("image") && types.includes("video");
            }""", timeout=15000)
            await page.evaluate("() => { window.__caEditor.zoomToFit({ animation: {duration: 0} }); }")
            await page.wait_for_function("() => [...document.querySelectorAll('video')].some(v => v.readyState >= 2)")
            assets = await page.evaluate("""() => {
              const ed = window.__caEditor;
              return ed.getCurrentPageShapes().filter(s => ['image', 'video'].includes(s.type)).map(s => {
                const a = ed.getAsset(s.props.assetId);
                return {shape: s.id, type: s.type, asset: a?.id, width: a?.props.w, height: a?.props.h, src: a?.props.src};
              });
            }""")
            assert [a["type"] for a in assets] == ["image", "video"], assets
            assert (assets[0]["width"], assets[0]["height"]) == (1536, 2048), assets
            assert assets[0]["shape"] == state["first_placed"], assets
            await page.evaluate("() => { const ed = window.__caEditor; ed.selectNone(); ed.zoomToFit({animation:{duration:0}}); }")
            await page.wait_for_function("() => [...document.querySelectorAll('.tl-shape[data-shape-type=image] img.tl-image')].some(i => i.complete && i.naturalWidth > 0)")
            video_name = re.search(r"filename=([^&]+)", assets[1]["src"]).group(1)
            video = page.locator(f'.tl-shape[data-shape-id="{assets[1]["shape"]}"] video.tl-video')
            await video.wait_for()
            video_box = await video.bounding_box()
            assert video_box and video_box['x'] >= 400 and video_box['width'] > 200
            await page.mouse.move(video_box['x'] + video_box['width']/2, video_box['y'] + video_box['height']/2)
            try:
                await page.wait_for_function("""name => [...document.querySelectorAll('video')].some(v=>
                    (v.currentSrc || v.src).includes(name) && v.readyState>=2 && v.getBoundingClientRect().left>=400)""",
                    arg=video_name, timeout=8000)
            except Exception:
                diag = await page.evaluate("""() => [...document.querySelectorAll('video')].map(v=>({
                    src:v.currentSrc || v.src, ready:v.readyState,bounds:v.getBoundingClientRect().toJSON()}))""")
                (ROOT / "video-dom-diagnostic.json").write_text(json.dumps(diag,indent=2)+"\n")
                await page.screenshot(path=str(ROOT / "video-dom-diagnostic.png"))
                raise
            await page.evaluate("() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
            measured = await page.evaluate("""name => [...document.querySelectorAll('video')]
                .filter(v => (v.currentSrc || v.src).includes(name) && v.readyState>=2 && v.getBoundingClientRect().left>=400)
                .map(v=>({seconds:v.duration,width:v.videoWidth,height:v.videoHeight,muted:v.muted,loop:v.loop,
                    bounds:v.getBoundingClientRect().toJSON()}))""", video_name)
            assert any(v["seconds"] == SECONDS and v["width"]*4 == v["height"]*3 and v["muted"] and v["loop"]
                       for v in measured), measured
            await page.screenshot(path=str(ROOT / "full-canvas.png"))
            assert [model for model, _ in mock_ws["submits"]] == [STILL, WAN], mock_ws["submits"]
            still, animation = [body for _, body in mock_ws["submits"]]
            assert animation["image"] == animation["last_image"]
            assert mock_ws["uploads"][animation["image"]]["data"] == _png(1536, 2048)
            assert {key: animation[key] for key in ("duration", "aspect_ratio", "generate_audio")} == {
                "duration": SECONDS, "aspect_ratio": "3:4", "generate_audio": False,
            }
            aw = await _asks_in_chat(state["chat"])
            assert len(aw) == 2 and aw[0]["kind"] == "question" and aw[1]["kind"] == "plan_quote", aw
            assert aw[0]["answers"] == EXPECTED_ANSWERS
            asks_http = [event for event in responses if "/asks/" in event["path"]]
            assert len(asks_http) == 2 and all(event["status"] == 202 for event in asks_http), asks_http
            assert asks_http[0]["body"]["answers"] == EXPECTED_ANSWERS
            assert asks_http[1]["body"]["selected"] == ["start"]
            sends_http = [event for event in responses if SEND_ENDPOINT.search(event["path"])]
            assert sends_http == [send], sends_http
            assert sum("/wavespeed/run" in event["path"] for event in responses) == 2
            assert state["n"] == 7, state["n"]
            assert paid_guard.requested_count(BRIEF) == 1
            expected_cap = {"cap": 1, "user_count": 1, "used": {"": 1}}
            flow = [event for event in tool_responses if event["name"] == "animate_image"]
            assert len(flow) == 1 and flow[0]["guard_before"] == expected_cap, flow
            subsequent_wait = [event for event in tool_responses if event["name"] == "wait_generation"][-1]
            assert subsequent_wait["guard_before"] == expected_cap, subsequent_wait
            linked_arguments = next(arguments for name, arguments in state["mcp"] if name == "animate_image")
            assert linked_arguments["_approved_source"] == state["still_receipt"]
            public_refusal = await mcp._tools_call({"name": "animate_image", "arguments": linked_arguments}, external=True)
            assert public_refusal["isError"] and "Invalid approval parameters" in public_refusal["content"][0]["text"]
            assert len(mock_ws["submits"]) == 2
            print("VERIFIED PRIMARY COUNT", expected_cap, "AND EXTERNAL APPROVAL REFUSAL", flush=True)
            assert [event["model_id"] for event in mock_ws["quotes"]] == [STILL, WAN, STILL, WAN]
            blocks = [b for m in chat_store.list_messages(state["chat"]) for b in (m.get("blocks") or [])]
            visible_surface = await page.locator("body").inner_text()
            model_names = ["GPT Image 2.6 Flare", "Wan 3.0", STILL, WAN]
            model_labels = [label for label in model_names if label in visible_surface]
            usage_rows = store.list_usage_events()
            approved_image_estimates = [row for row in usage_rows
                                        if row["kind"] == "paid_call" and row["tool"] == "generate_image"
                                        and row["call_id"].startswith("quote:")]
            assert len(approved_image_estimates) == 1, usage_rows
            [approved_image_estimate] = approved_image_estimates
            assert approved_image_estimate["status"] == "done", approved_image_estimate
            assert approved_image_estimate["amount_usd"] == 0.12, approved_image_estimate
            assert approved_image_estimate["call_id"].endswith(":1"), approved_image_estimate
            assert approved_image_estimate["artifact_ids"] == [state["first_id"]], approved_image_estimate
            assert state["still_receipt"]["shape_id"] == state["first_placed"]
            (ROOT / "full-wire.json").write_text(json.dumps({
                "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                "dist_tree": subprocess.check_output(["git", "rev-parse", "HEAD:dist"], text=True).strip(),
                "brief_source": "https://github.com/ganjmeng/ComfyArt/issues/1138",
                "exact_user_send": send, "question_steps": view,
                "question_answers": EXPECTED_ANSWERS, "scripted_tool_quote": state["scripted_quote_steps"],
                "quote_lines": lines, "quote_prices": prices, "quote_count": 1, "asks": aw, "browser_network": responses,
                "canvas_assets": assets, "still_placement": state["still_receipt"], "tool_responses": tool_responses,
                "video_element_measurements": measured, "explicit_duration_seconds": SECONDS,
                "uploaded_frame_sha256": hashlib.sha256(mock_ws["uploads"][animation["image"]]["data"]).hexdigest(),
                "requested_media_count": paid_guard.requested_count(BRIEF), "linked_tool_arguments": linked_arguments,
                "external_approval_refusal": public_refusal,
                "llm_requests": state["n"], "supplier": "loopback mock", "external_spend_usd": 0,
                "visible_model_labels": model_labels,
                "mock_provider_posts": mock_ws["submits"], "mock_price_posts": mock_ws["quotes"],
                "still_shape_used": state["first_placed"], "transcript_blocks": blocks,
                "approved_image_estimate": approved_image_estimate,
                "completion": RESULT,
            }, ensure_ascii=False, indent=2, default=str) + "\n")
            assert model_labels == [], model_labels
            await browser.close()
    finally:
        (ROOT / "last-diagnostic.json").write_text(json.dumps({
            "state": state, "submits": mock_ws["submits"], "quotes": mock_ws["quotes"],
            "http_responses": responses, "tool_responses": tool_responses,
        }, ensure_ascii=False, indent=2, default=str) + "\n")
        _cancel_asks(state.get("chat") or "")
        await cdn.close()
