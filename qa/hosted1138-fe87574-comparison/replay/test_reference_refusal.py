"""Verify one visible capability explanation and a clean stop in built-in Chromium."""
import asyncio
import json
import os
import hashlib
import re
import subprocess
from pathlib import Path

from playwright.async_api import async_playwright

from ComfyArt.api import bot_turns, chat_store, paid_guard
from ComfyArt.api.bot_turns import ACTIVE_TURNS
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
import test_e2e_comment_edit as app_fixture
from test_e2e_comment_edit import app_url
from test_a_class_fullapp_e2e_911 import (
    local_agent, ws_forward, _asks_in_chat, _calls, _cancel_asks, _bind_open_project, _reply,
)
from test_product_packaging_quote_e2e_959 import _send_text
from test_wavespeed import _png
from component_animate import mock_ws

FIXTURES = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("POSTER_ARTIFACTS", FIXTURES)).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
STILL = "openai/gpt-image-2.6-flare/text-to-image"
BRIEF = (
    "为原创香氛品牌「桐灯 TONG」做一张竖版动态海报：主视觉是一支玻璃香氛瓶，"
    "背后是缓慢飘动的暖色光雾，标题「桐灯」，副题「一室暖光」，用于小红书封面循环。"
    "请先和我确认构图层级、动效范围和画幅比例，先不要出图\n附图只用于额外动效参考。"
)
OTHER = "同意 4 秒静音循环，不要推镜、不要品牌蓝、不指定字体。"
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
        "id": "motion", "prompt": "用于小红书循环时，哪些细节可以动？可在其他项确认长度，建议 4 秒静音。",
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
EXPECTED_ANSWERS = {
    "composition": {"selected": ["A"]},
    "motion": {"selected": ["A", "B", "C"], "other_text": OTHER},
    "ratio": {"selected": ["A"]},
}
SEND_ENDPOINT = re.compile(r"/bot/(?:chats/[^/?]+/)?send(?:\?|$)")
STILL_ARGS = {"prompt": "Centered fragrance bottle and warm mist; render 桐灯 and 一室暖光.", "ratio": "3:4", "count": 1}
VIDEO_ARGS = {"prompt": "Slow mist and reflection. Static camera; subtle text breathing.",
              "ratio": "3:4", "duration": 4, "loop": True, "generate_audio": False}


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
                {"tool": "animate_image", "text": "静音短循环", "source_step": 1,
                 "arguments": {**VIDEO_ARGS, "refs": ["loose:1"]}},
            ]
            state["scripted_quote_steps"] = steps
            return distinguish(_calls(("quote_plan", {"steps": steps})))
        return _reply("请确认保留循环还是额外参考图。")

    return respond


async def test_animation_reference_refusal(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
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
    turn_done = []
    broadcast = bot_turns.broadcast

    def observe_turn_done(event, payload):
        if event == "turn_done":
            turn_done.append(payload.copy())
        return broadcast(event, payload)

    monkeypatch.setattr(bot_turns, "broadcast", observe_turn_done)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    catalog = json.loads((Path.cwd() / "tests/fixtures/wavespeed_catalog_subset.json").read_text())
    monkeypatch.setattr(app_fixture, "MODELS", list(catalog.values()))
    mock_ws["price"][STILL] = 0.12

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
                    or any(route in response.url for route in ("/asks/", "/bot/runs/", "/wavespeed/run", "/wavespeed/quote", "/wavespeed/price", "/mcp_command_result"))
                ):
                    responses.append({"path": response.url, "status": response.status, "body": response.request.post_data_json})

            page.on("response", capture)
            reference = ROOT / "synthetic-reference.png"
            reference.write_bytes(_png(96, 96))
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(reference))
            await page.get_by_test_id("user-ref-chip").wait_for(timeout=15000)

            async def current_media():
                return await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                    .filter(s => s.type === 'image' || s.type === 'video')
                    .map(s => ({shape: s.id, type: s.type, asset: s.props.assetId})).sort((a, b) => a.shape.localeCompare(b.shape))""")

            media_before = await current_media()
            async with page.expect_response(
                lambda response: response.request.method == "POST" and SEND_ENDPOINT.search(response.url)
            ) as send_response:
                await _send_text(page, BRIEF)
            send = await trace(await send_response.value)
            assert send["status"] == 200 and send["body"]["text"] == BRIEF and len(send["body"].get("refs") or send["body"].get("attachments") or []) == 1, send
            assert send["body"].get("skill") and not send["body"].get("preset"), send
            print("SENT LOCKED BRIEF PLUS EXPLICIT MOTION REFERENCE", flush=True)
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
                artifact = f"reference-0{idx}-question-{name}.png"
                await page.mouse.move(2, 2)
                await question.screenshot(path=str(ROOT / artifact))
                view.append({"question": spec["id"], "selected_on_entry": [], "letters": letters, "screenshot": artifact})
                for letter in chosen:
                    await block.locator("button.ca-q__opt").nth(ord(letter) - ord("A")).click()
                if name == "motion":
                    assert letters[-1] == "E", letters
                    await other.fill(OTHER)
                    assert await block.locator(".ca-q__opt[data-on] .ca-q__letter").all_inner_texts() == ["A", "B", "C", "E"]
                    await question.screenshot(path=str(ROOT / "reference-04-motion-selected.png"))
                assert not mock_ws["quotes"] and not mock_ws["submits"]
                assert await page.get_by_test_id("chat-inline-planquote").count() == 0
            submit = question.locator(".ca-q__submit")
            assert "提交" in await submit.inner_text()
            await submit.click()
            print("ANSWERED ONE CARD", EXPECTED_ANSWERS, flush=True)

            async def wait_turn_done(index):
                for _ in range(240):
                    if len(turn_done) >= index and state["chat"] not in ACTIVE_TURNS:
                        return turn_done[index - 1]
                    await asyncio.sleep(0.05)
                raise AssertionError(f"turn {index} did not settle")

            first_done = await wait_turn_done(1)
            expected = "当前没有可用的动画模型能同时保留指定帧、额外参考素材和所选设置。本次未提交，也未扣费。"
            await page.wait_for_function("(expected) => document.body.innerText.includes(expected)", arg=expected, timeout=10000)
            text = await page.locator("body").inner_text()
            reason_count = text.count(expected)
            retry = page.get_by_role("button", name=re.compile(r"^(重试|继续|继续生成|Retry|Continue|Continue generating)$", re.I))
            retry_names = await retry.all_inner_texts()
            inline_notices = await page.locator(".ca-chat__notice:visible").all_inner_texts()
            quote_card_count = await page.get_by_test_id("chat-inline-planquote").count()
            messages = chat_store.list_messages(state["chat"])
            blocks = [b for m in messages for b in (m.get("blocks") or [])]
            asks = await _asks_in_chat(state["chat"])
            visible_models = [m for m in catalog if m in text]
            media_after = await current_media()
            run_result = state.get("result")
            result_run = run_result.run if run_result is not None else None
            run_id = result_run["run_id"] if result_run else None
            persisted = store.get_run(run_id) if run_id else None
            db_run = ({key: persisted.get(key) for key in
                       ("id", "status", "status_detail", "chat_id", "message_id", "stop", "stop_reason", "lease_owner")}
                      if persisted else None)
            stops = [b for b in blocks if b.get("type") == "run_stop"]
            awaits = [event for event in responses if "/asks/" in event["path"]]
            paid_http = [event for event in responses if re.search(r"/wavespeed/(run|price|quote)(?:\?|$)", event["path"])]
            await page.screenshot(path=str(ROOT / "reference-refusal.png"))
            evidence = {
                "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                "dist_tree": subprocess.check_output(["git", "rev-parse", "HEAD:dist"], text=True).strip(),
                "catalog_snapshot_count": len(catalog), "reference_sha256": hashlib.sha256(reference.read_bytes()).hexdigest(),
                "exact_user_send": send, "scripted_quote_steps": state["scripted_quote_steps"],
                "question_steps": view, "asks": asks, "mock_price_posts": mock_ws["quotes"],
                "mock_provider_posts": mock_ws["submits"], "browser_http": list(responses),
                "visible_text": text, "visible_capability_reason": expected, "visible_capability_count": reason_count,
                "visible_retry_controls": retry_names, "visible_inline_notices": inline_notices,
                "visible_quote_cards": quote_card_count,
                "visible_model_ids": visible_models, "browser_paid_http": paid_http,
                "chat_statuses": [[m.get("role"), m.get("status")] for m in messages],
                "structured_run_stops": stops, "run_result": result_run,
                "first_turn_done": first_done, "persisted_run": db_run,
                "mock_llm_requests": state["n"], "canvas_media_before": media_before, "canvas_media_after": media_after,
                "transcript_blocks": blocks, "external_spend_usd": 0,
            }

            def save():
                (ROOT / "reference-wire.json").write_text(
                    json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n"
                )

            save()
            assert reason_count == 1, text
            assert retry_names == [] and inline_notices == [], (retry_names, inline_notices)
            quote_results = [b for b in blocks if b.get("type") == "tool_result" and b.get("name") == "quote_plan"]
            assert len(quote_results) == 1 and expected in quote_results[0].get("text", ""), quote_results
            assert quote_card_count == 0 and not mock_ws["quotes"] and not mock_ws["submits"] and not paid_http
            assert media_before == media_after, (media_before, media_after)
            assert len(asks) == 1 and asks[0]["kind"] == "question" and asks[0]["answers"] == EXPECTED_ANSWERS
            assert len(awaits) == 1 and awaits[0]["status"] == 202 and awaits[0]["body"]["answers"] == EXPECTED_ANSWERS
            assert not visible_models
            assert state["n"] == 2, state["n"]
            assert all(not stop.get("can_continue") and not (stop.get("copy") or {}).get("action")
                       for stop in stops), stops
            assert result_run and result_run["log"]["paid_calls"] == 0, result_run
            assert result_run["status"] == "stopped" and result_run["stop"]["code"] == "error:quote_route_refused", result_run
            assert db_run and db_run["status"] == "stopped" and db_run["stop"] == result_run["stop"], db_run
            assert first_done["run"] == {key: result_run[key] for key in ("run_id", "status", "stop")}, first_done

            continue_url = app_url.split("/comfyart/")[0] + f"/api/comfyart/bot/runs/{run_id}/continue"
            denied = await page.request.post(continue_url, data={"lang": "zh"})
            continue_body = await denied.json()
            evidence["closed_run_continue"] = {"path": continue_url, "status": denied.status, "body": continue_body}
            save()
            assert denied.status == 409 and "stopped" in str(continue_body), continue_body
            assert len(turn_done) == 1 and state["n"] == 2

            changed = "取消额外参考图，只需确认收到这个修改。"
            acknowledged = "已收到取消额外参考图的调整。"
            state["respond"] = lambda _messages, _index: _reply(acknowledged)
            async with page.expect_response(
                lambda response: response.request.method == "POST" and SEND_ENDPOINT.search(response.url)
            ) as updated_response:
                await _send_text(page, changed)
            edited = await trace(await updated_response.value)
            second_done = await wait_turn_done(2)
            second_run = second_done["run"]
            evidence["adjusted_request"] = {"send": edited, "turn_done": second_done}
            evidence["network_after_adjustment"] = responses
            save()
            assert edited["status"] == 200 and edited["path"] == send["path"] and edited["body"]["text"] == changed
            assert edited["body"]["refs"] == [], edited
            assert second_done["status"] == "done" and second_run["status"] == "done", second_done
            await page.wait_for_function("(body) => document.body.innerText.includes(body)", arg=acknowledged, timeout=5000)
            assert first_done["chat_id"] == second_done["chat_id"] and second_run["run_id"] != run_id, second_done
            assert store.get_run(run_id)["status"] == "stopped" and store.get_run(second_run["run_id"]), second_run
            assert not mock_ws["quotes"] and not mock_ws["submits"]
            await page.screenshot(path=str(ROOT / "reference-adjusted-request.png"))
            print("VERIFIED ONE REASON, NO RETRY/PRICE/CARD/SUBMIT, 409 CONTINUE AND FRESH ADJUSTED TURN", result_run["stop"], flush=True)
            await browser.close()
    finally:
        (ROOT / "last-reference-diagnostic.json").write_text(json.dumps({
            "state": state, "submits": mock_ws["submits"], "quotes": mock_ws["quotes"],
            "http_responses": responses, "tool_responses": tool_responses,
        }, ensure_ascii=False, indent=2, default=str) + "\n")
        _cancel_asks(state.get("chat") or "")
    