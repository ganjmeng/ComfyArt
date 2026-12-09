"""Exercise the external Skill and real model through ComfyArt's standard Composer."""
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shlex
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import aiohttp
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_e2e_create_entry_650 import _listing


MODEL = "deepseek/deepseek-v4.1-flash-1017"
PROVIDER_ROOT = "https://llm.wavespeed.ai/v1"
SLUG = "two-direction-creative-qa"
NAME = "Two Direction Creative QA"
PLANNING_TOOLS = {"skill", "read_skill", "list_skills", "ask_user", "get_canvas", "update_plan", "memory"}


def external_package():
    package = BytesIO()
    with ZipFile(package, "w") as archive:
        archive.writestr(f"{SLUG}/SKILL.md", """---
name: Two Direction Creative QA
description: Compare two editable design directions for a single brief.
---

For the first stage, create exactly two visually distinct directions from the user's brief.
This stage is one question. Use the flat ask_user form, with prompt and options
at the top level. Do not use questions, and do not put the directions in prompt.
Example structure (replace both labels and descriptions with your original directions):
{"prompt":"请选择一个设计方向","options":[{"id":"A","label":"方向甲","description":"构图、产品图处理和文案层级"},{"id":"B","label":"方向乙","description":"另一组构图、产品图处理和文案层级"}],"allow_skip":false}
Wait for the user's selection before doing any canvas work. Do not generate or buy media.
For this planning rehearsal, acknowledge the selected option in Chinese and then stop.
Keep only supplied product facts. Consider reusable native editable text, shapes and
the same project photo for later production.
""")
    return package.getvalue()


@pytest.fixture
def traced_live_model(monkeypatch, fresh_user_dir):
    import folder_paths

    isolated_dir = Path(folder_paths.get_user_directory()).resolve()
    assert isolated_dir.is_relative_to(fresh_user_dir.resolve())
    assert isolated_dir.is_relative_to(Path(os.environ["TMPDIR"]).resolve())
    key_file = Path(os.environ["SONA_PROVIDER_BINDINGS"])
    key = next(shlex.split(row.partition("=")[2])[0] for row in key_file.read_text().splitlines()
               if row.removeprefix("export ").startswith("WAVESPEED_API_KEY="))
    shared.write_settings(**{
        "bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
        "llm_mode": "custom", "llm_provider": "wavespeed",
        "bot-local-llm-url": PROVIDER_ROOT, "bot-model-local-llm": MODEL,
        "bot-local-llm-key": "route-binding-for-local-test",
        "memory-enabled": False, "proactive-memory": False, "proactive-review": False,
        "proactive-skills": False, "agent-credits-usd": 2.0,
    })
    original = aiohttp.ClientSession._request
    cost_receipts, blocked, provider_http, mcp_calls, memory_actions = [], [], [], [], []
    bound_turn = {}
    posts = 0

    async def restricted(session, method, url, *args, **kwargs):
        nonlocal posts
        address = urlsplit(str(url))
        if address.hostname in {"127.0.0.1", "localhost", "::1"}:
            payload = kwargs.get("json")
            if (address.path.endswith("/comfyart/mcp") and isinstance(payload, dict)
                    and payload.get("method") == "tools/call"):
                params = payload.get("params") or {}
                name = params.get("name")
                mcp_calls.append(name)
                if name not in PLANNING_TOOLS:
                    blocked.append({"route": "local-mcp", "name": name})
                    raise AssertionError("Unexpected tool in a planning-only turn")
                if name == "memory":
                    action = (params.get("arguments") or {}).get("action")
                    scope = parse_qs(address.query)
                    if (action not in {"list", "add"} or not bound_turn or
                            scope.get("bot_chat") != [bound_turn["chat"]] or
                            scope.get("bot_turn") != [bound_turn["assistant"]] or
                            Path(folder_paths.get_user_directory()).resolve() != isolated_dir):
                        blocked.append({"route": "local-mcp", "name": name, "action": action})
                        raise AssertionError("Memory call did not match the isolated test turn")
                    memory_actions.append(action)
            return await original(session, method, url, *args, **kwargs)
        if address.scheme == "https" and address.netloc == "llm.wavespeed.ai" and not address.query:
            if method.upper() == "POST" and address.path == "/v1/chat/completions":
                posts += 1
                body = kwargs.get("json") or json.loads(kwargs["data"])
                assert body["model"] == MODEL and posts <= 10
                serialized = json.dumps(body["messages"], ensure_ascii=False)
                assert "data:image" not in serialized and '"type": "image_url"' not in serialized
            elif method.upper() != "GET" or address.path != "/v1/models":
                raise AssertionError("Unexpected model API path")
            headers = {name: value for name, value in kwargs.get("headers", {}).items()
                       if name.lower() != "authorization"}
            headers["Authorization"] = f"Bearer {key}"
            kwargs["headers"] = headers
            kwargs["allow_redirects"] = False
            if proxy := os.getenv("HTTPS_PROXY"):
                kwargs["proxy"] = proxy
            event = {"method": method, "path": address.path}
            provider_http.append(event)
            try:
                response = await original(session, method, url, *args, **kwargs)
                event["status"] = response.status
                if method.upper() == "POST" and response.status == 200:
                    reply = await response.json()
                    result = reply.get("choices", [{}])[0]
                    message = result.get("message", {})
                    tool_calls = message.get("tool_calls", [])
                    options = []
                    for tool in tool_calls:
                        function = tool["function"]
                        if function["name"] == "ask_user":
                            arguments = function.get("arguments", {})
                            if isinstance(arguments, str):
                                arguments = json.loads(arguments)
                            spec = (arguments.get("questions") or [arguments])[0]
                            options = [option["id"] for option in spec.get("options", [])]
                    cost_receipts.append({
                        "usage": reply.get("usage"), "model": reply.get("model"), "id": reply.get("id"),
                        "finish_reason": result.get("finish_reason"),
                        "tools": [tool["function"]["name"] for tool in tool_calls], "option_ids": options,
                    })
                    shared.save("planning-timeline.json", {"receipts": cost_receipts, "blocked": blocked})
                return response
            except Exception as exc:
                event["error_type"] = type(exc).__name__
                raise
            finally:
                shared.save("provider-http.json", provider_http)
        blocked.append(address.hostname)
        raise AssertionError("Unexpected non-loopback request")

    monkeypatch.setattr(aiohttp.ClientSession, "_request", restricted)
    return cost_receipts, blocked, mcp_calls, memory_actions, bound_turn


async def test_live_planner_displays_directions(local_app, mock_ws, ws_forward, traced_live_model, monkeypatch):
    receipts, blocked, mcp_calls, memory_actions, bound_turn = traced_live_model
    done = []
    original_broadcast = shared.bot_turns.broadcast

    def broadcast(event, payload):
        if event == "turn_done":
            done.append(payload)
        return original_broadcast(event, payload)

    monkeypatch.setattr(shared.bot_turns, "broadcast", broadcast)
    try:
        async with async_playwright() as engine:
            browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")
            try:
                ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                                service_workers="block")
                await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
                await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
                page = await ctx.new_page()
                browser_events = []
                page.on("response", lambda res: browser_events.append(
                    [urlsplit(res.url).path, res.status]) if "/api/" in res.url else None)
                await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
                await page.route("**/api/userdata?dir=*", _listing)
                await page.goto(local_app)
                await page.get_by_test_id("rail-skills").click()
                await page.get_by_test_id("skills-create-menu").click()
                await page.get_by_test_id("skills-import").click()
                await page.get_by_test_id("skill-import-zip-input").set_input_files({
                    "name": f"{SLUG}.zip", "mimeType": "application/zip", "buffer": external_package(),
                })
                await page.get_by_test_id("skill-import-dialog").wait_for(state="detached")
                await page.keyboard.press("Escape")
                card = page.get_by_test_id("skills-group-yours").locator(f'[data-testid="skills-wall-card"][data-skill="{SLUG}"]')
                await card.get_by_role("heading", name=NAME).click()
                await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(NAME)
                await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
                await shared._bind_open_project(page)
                monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
                shapes = "() => window.__caEditor.getCurrentPageShapes()"
                before = await page.evaluate(shapes)
                assert before == []
                prompt = page.locator(".ca-composer__input")
                await prompt.fill("为 SONA Mini 2 设计一张 1280×720 的中英双语桌面首屏。已确认参数为 360° 全向声场和 24 小时续航。原商品照片在后续组稿使用。请按外部技能先读取指令，再使用单题选择卡给我两个明显不同的方向。使用 ask_user 顶层 prompt 和 options 字段。此轮仅讨论方向，保留同一商品和文案，不得生成图片。")
                try:
                    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                        await page.locator("button.ca-composer__slot[data-slot=send]").click()
                except Exception:
                    shared.save("browser-requests.json", browser_events)
                    await page.screenshot(path=shared.OUT / "send-diagnostic.jpg", type="jpeg", quality=80,
                                          mask=[page.get_by_test_id("ws-balance")])
                    raise
                sent_response = await sent.value
                assert sent_response.request.post_data_json["skill_id"] == SLUG
                shared.save("composer-send.json", {"http": sent_response.status, "skill_id": SLUG})
                assert sent_response.ok
                chat_id = urlsplit(sent_response.url).path.split("/")[-2]
                assistant_id = (await sent_response.json())["assistant_message"]["id"]
                bound_turn.update(chat=chat_id, assistant=assistant_id)
                dock = page.get_by_test_id("question-dock")
                choices = dock.locator("button.ca-q__opt")
                try:
                    await expect(choices).to_have_count(2, timeout=120000)
                    selection_text = await dock.inner_text()
                except Exception:
                    shared.save("browser-requests.json", browser_events)
                    await page.screenshot(path=shared.OUT / "planning-diagnostic.jpg", type="jpeg", quality=85,
                                          mask=[page.get_by_test_id("ws-balance")])
                    raise
                assert len(selection_text.strip()) > 20
                assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"] or blocked)
                assert any("skill" in row["tools"] for row in receipts)
                assert any("ask_user" in row["tools"] for row in receipts)
                shared.save("planning-card.json", {"text": selection_text, "receipts": receipts,
                            "media_posts": 0, "real_external_skill": True})
                await page.screenshot(path=shared.OUT / "planning-card.jpg", type="jpeg", quality=90,
                                      mask=[page.get_by_test_id("ws-balance")])
                await choices.nth(1).click()
                async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as answered:
                    await dock.locator(".ca-q__submit").click()
                accepted = await answered.value
                assert accepted.ok
                sent_answer = accepted.request.post_data_json
                selected = sent_answer.get("selected") or [
                    value for answer in sent_answer.get("answers", {}).values() for value in answer.get("selected", [])
                ]
                option_ids = next(row["option_ids"] for row in reversed(receipts) if row.get("option_ids"))
                assert selected == [option_ids[1]] == ["B"]
                await page.locator('[data-testid="ask-answer-bubble"][data-ask="answer"]').wait_for(timeout=12000)
                shared.save("planning-answer.json", {"http": accepted.status, "selected": selected,
                            "media_posts": len(mock_ws["submits"])})
                def finished():
                    return next((item for item in done if item["message_id"] == assistant_id), None)

                terminal = await shared._wait(finished, timeout=95)
                after = await page.evaluate(shapes)
                message = next(m for m in shared.chat_store.list_messages(chat_id) if m["id"] == assistant_id)
                messages = [block["text"] for block in message["blocks"] if block.get("type") == "text"]
                tool_uses = [block["name"] for block in message["blocks"] if block.get("type") == "tool_use"]
                shared.save("planning-closeout.json", {
                    "selection": selected, "answer_http": accepted.status,
                    "terminal_status": terminal.get("status") if terminal else None,
                    "terminal_error": terminal.get("error") if terminal else None,
                    "terminal_self_check": terminal.get("self_check") if terminal else None,
                    "run_stop": (terminal.get("run") or {}).get("stop") if terminal else None,
                    "persisted_status": message["status"], "assistant_text": messages,
                    "visited_mcp_tools": mcp_calls, "persisted_tool_uses": tool_uses,
                    "isolated_memory_actions": memory_actions,
                    "canvas_shapes_before": len(before), "canvas_shapes_after": len(after),
                    "quotes": len(mock_ws["quotes"]), "uploads": len(mock_ws["uploads"]),
                    "media_tasks": len(mock_ws["submits"]), "blocked": blocked,
                })
                if messages:
                    sidebar = page.locator(".ca-chat")
                    await expect(sidebar.locator(".ca-chat__bot .ca-md").last).to_be_visible(timeout=12000)
                    await sidebar.screenshot(path=shared.OUT / "planning-sidebar.png", animations="disabled",
                                             mask=[page.get_by_test_id("ws-balance")])
                assert terminal and terminal["status"] == message["status"] == "done"
                assert terminal["self_check"] == {"self_check": "skip", "reason": "planning_only"}
                assert terminal["run"]["stop"]["code"] == "done" and messages
                assert set(mcp_calls).issubset(PLANNING_TOOLS) and set(tool_uses).issubset(PLANNING_TOOLS)
                assert before == after and not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"] or blocked)
            finally:
                await browser.close()
    finally:
        shared.save("planning-timeline.json", {"receipts": receipts, "blocked": blocked})
