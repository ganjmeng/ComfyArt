"""Native skill-plaza start and exact Local placement price using loopback WaveSpeed."""
import asyncio
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

from aiohttp import web
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import gen_ledger, providers
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _last_tool_json, _reply, _wait, local_agent, ws_forward
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url

MODEL = "openai/gpt-image-2.6-flare/text-to-image"
SKILL = "meta-ads-creative-director"
PROMPT = "AEROBREW Mini staged engineering board request. Offline transport fixture."
BRIEF = Path(__file__).with_name("frozen-brief.txt").read_text(encoding="utf-8")

@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    models = {item["model_id"]: item for item in host.MODELS}
    models[MODEL] = host.FIXTURE[MODEL]
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    stamp = Image.new("RGB", (2048, 1152), "#244867")
    ImageDraw.Draw(stamp).text((70, 70), "OFFLINE TRANSPORT FIXTURE / Stage 2", fill="white")
    binary = BytesIO()
    stamp.save(binary, format="PNG")
    monkeypatch.setattr(host, "RESULT", binary.getvalue())
    handle = web.Application._handle
    state = None
    quote_lines, upload_events, actions, supplier_polls = [], [], [], []

    async def observe(server, request):
        if request.method == "GET" and request.path.startswith("/api/v3/predictions/"):
            supplier_polls.append(request.path)
        if request.method == "POST" and request.path == "/api/v3/model/price":
            body = await request.json()
            quote_lines.append({"model": body.get("model_id"), "input": body.get("input"),
                                "usd": state["price"].get(body.get("model_id"))})
        elif request.method == "POST" and request.path.endswith("/answer"):
            action = await request.json()
            actions.append(action.get("selected") or [item["selected"] for item in action.get("answers", {}).values()])
        elif request.method == "POST" and request.path == "/api/v3/media/upload/binary":
            upload_events.append(True)
        elif request.method == "POST" and request.path == f"/api/v3/{MODEL}" and state.get("omit_task_id"):
            state["submits"].append((MODEL, await request.json()))
            status = state["fixture_receipt_http"]
            return web.json_response({"code": status, "data": {"status": "created"}}, status=status)
        return await handle(server, request)

    monkeypatch.setattr(web.Application, "_handle", observe)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"][MODEL] = .75
        state.update(quote_lines=quote_lines, upload_events=upload_events, actions=actions, result_png=binary.getvalue(), supplier_polls=supplier_polls)
        yield state

@pytest.mark.parametrize("scenario, price", [("rise", 1.20), ("same", .75), ("lower", .65), ("no-receipt", .75), ("provider-503", .75)])
async def test_local_stage2_real_browser_approved_price(app_url, mock_ws, local_agent, ws_forward, monkeypatch, scenario, price):
    out = Path(os.environ["MANUAL_QUOTE_OUT"]) / scenario
    out.mkdir()
    provider, state = local_agent
    store = SqliteRunStore()
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins[0] == os.environ["LOCAL_PINNED_HEAD"]
    assert pins[2] == os.environ["LOCAL_PINNED_DIST"]
    job = {"skill": SKILL, "stage": 2, "count": 1, "refs": [], "model": MODEL, "prompt": PROMPT, "ratio": "4:5"}
    ask = {"prompt": "主要投放在哪些位置？（可多选）", "options": [
        {"id": "A", "label": "Feed 4:5"}, {"id": "B", "label": "Story 9:16"}], "allow_other": True}
    quote = {"require_confirmation": True, "steps": [{"tool": "generate_image", "text": PROMPT, "arguments": job}]}
    browser_wire, browser_requests, tool_result, canvas_result = [], [], [], {}
    screenshots = scenario == "rise"
    mock_ws["omit_task_id"] = scenario in {"no-receipt", "provider-503"}
    mock_ws["fixture_receipt_http"] = 503 if scenario == "provider-503" else 200
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_threshold", LocalLlmProvider._threshold.__get__(provider))
    original_mcp = provider._mcp_call_tool

    async def capture(session, endpoint, name, arguments):
        text, media = await original_mcp(session, endpoint, name, arguments)
        if name in ("generate_image", "wait_generation"):
            row = json.loads(text)
            tool_result.append({"tool": name, "content": row})
        return text, media

    monkeypatch.setattr(provider, "_mcp_call_tool", capture)

    def respond(messages, index):
        if index == 0:
            step = ("skill", {"action": "read", "name": SKILL})
        elif index == 1:
            step = ("ask_user", ask)
        elif index == 2:
            assert _last_tool_json(messages, "selected")["selected"] == ["A"]
            step = ("quote_plan", quote)
        elif index == 3:
            assert _last_tool_json(messages, "start")["start"] is True
            step = ("generate_image", job)
        elif index == 4 and scenario in ("same", "lower"):
            step = ("wait_generation", {"ids": _last_tool_json(messages, "ids")["ids"], "timeout_s": 16})
        else:
            return _reply("本机工程回放结束。")
        result = _calls(step)
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"local-stage2-reprice-{index}"
        return result

    state["respond"] = respond

    def receipt():
        return {"pins": pins, "scenario": scenario, "user_answer": "Feed 4:5", "planned_phase": 2, "refs": 0,
                "browser_run": browser_wire, "browser_requests": browser_requests,
                "tool_results": tool_result, "canvas_result": canvas_result, "provider_prices": mock_ws["quote_lines"],
                "paid_submits": mock_ws["submits"], "provider_uploads": len(mock_ws["upload_events"]),
                "actions": mock_ws["actions"], "external_requests": 0, "actual_usd": "0",
                "fixture_receipt_http": mock_ws["fixture_receipt_http"], "supplier_poll_count": len(mock_ws["supplier_polls"])}

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(base_url=app_url, viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light');localStorage.setItem('comfyart.e2e','1')")
        try:
            await page.goto(app_url)
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            project, _ = await _bind_open_project(page)
            assert project
            await page.locator(".ca-composer__input").fill(BRIEF)
            await page.locator(".ca-composer__input").press("Enter")
            dock = page.get_by_test_id("question-dock")
            await dock.locator(".ca-q__opt").filter(has_text="Feed 4:5").click(timeout=15000)
            await dock.locator(".ca-q__submit").click()
            card = page.get_by_test_id("chat-inline-planquote").filter(has_text="75 积分")
            await expect(card).to_be_visible(timeout=16000)
            assert len(mock_ws["quote_lines"]) == 1 and mock_ws["quote_lines"][0]["usd"] == .75
            assert mock_ws["quote_lines"][0]["input"]["aspect_ratio"] == "16:9"
            assert not mock_ws["submits"] and not mock_ws["upload_events"]
            if screenshots:
                await page.screenshot(path=out / "01-native-75.jpg", quality=85, animations="disabled")
            mock_ws["price"][MODEL] = price
            async with page.expect_response(lambda response: response.request.method == "POST" and urlsplit(response.url).path.endswith("/wavespeed/run")) as observed:
                await card.get_by_test_id("chat-inline-confirm-ok").click()
            response = await observed.value
            request = response.request.post_data_json
            inputs = request["inputs"]
            browser_requests.append({"has_internal_ticket": bool(request.get("_paid_handoff")),
                                     "model": inputs.get("model"), "width": inputs.get("width"), "height": inputs.get("height")})
            assert browser_requests[0] == {"has_internal_ticket": True, "model": MODEL, "width": 2048, "height": 1152}
            data = await response.json()
            error = data.get("error") or {}
            browser_wire.append({"status": response.status, "kind": error.get("kind")})
            assert await _wait(lambda: state["result"] is not None, timeout=30)
            assert len(mock_ws["quote_lines"]) == 2
            exact = mock_ws["quote_lines"][-1]
            assert exact["usd"] == price and exact["input"]["aspect_ratio"] == "16:9"
            assert PROMPT in exact["input"]["prompt"]
            assert not mock_ws["upload_events"]
            images = page.locator('.tl-shape[data-shape-type="image"] img')
            if scenario == "rise":
                assert response.status == 400 and error["kind"] == "approvedQuoteChanged"
                assert not mock_ws["submits"]
                result, = tool_result
                assert result["content"]["kind"] == "approvedQuoteChanged" and result["content"]["submitted"] is False
                assert result["content"]["fallback_blocked"] is True
                await expect(page.get_by_text(re.compile("报价已更新.*尚未提交")).and_(page.locator(":visible")).first).to_be_visible()
                canvas_result.update(await page.evaluate("""() => ({
                    shape_types: window.__caEditor.getCurrentPageShapes().map(shape => shape.type).sort(),
                    holders: Array.from(document.querySelectorAll('.ca-gen-card')).map(card => ({
                        pending: card.hasAttribute('data-pending'), running: card.hasAttribute('data-running'),
                        text: card.innerText.trim()
                    }))
                })"""))
                await expect(page.locator(".ca-gen-card")).to_have_count(0)
                await expect(images).to_have_count(0)
                await page.screenshot(path=out / "02-repriced-no-placeholder.jpg", quality=85, animations="disabled")
            elif scenario in {"no-receipt", "provider-503"}:
                assert response.status == 502 and error["kind"] == "noTaskId"
                (model, payload), = mock_ws["submits"]
                assert model == MODEL and exact["input"] == payload
                result, = tool_result
                assert result["content"]["status"] == "unknown"
                assert result["content"]["possibly_billed"] is True and result["content"]["fallback_blocked"] is True
                await expect(page.locator('.ca-gen-card[data-pending="true"]')).to_have_count(1)
                await expect(images).to_have_count(0)
                assert not mock_ws["supplier_polls"]
                failures = [entry for entry in gen_ledger.failures() if entry.get("kind") == "noTaskId"]
                (diagnostic,) = failures
                assert diagnostic["task_id"] is None and diagnostic["possibly_billed"]
                assert diagnostic["generation_succeeded"] is False and diagnostic["diagnostic_source"] == "provider"
                assert diagnostic["quoted_usd"] == .75 and diagnostic["cost_usd"] is None
                if scenario == "provider-503":
                    assert diagnostic["reason"] == "submit returned HTTP 503", diagnostic
                canvas_result.update(pending_holders=1, delivered_images=0,
                                     ledger_diagnostic={"reason": diagnostic["reason"], "quoted_usd": diagnostic["quoted_usd"],
                                                        "actual_cost_usd": diagnostic["cost_usd"], "count": len(failures)})
                await page.evaluate("() => window.__caEditor.zoomToFit({ animation: { duration: 0 } })")
                await page.screenshot(path=out / "03-before-reopen-pending.jpg", quality=85, animations="disabled")
                pending_ids = set()
                for _ in range(80):
                    saved = await page.request.get(f"/api/comfyart/projects/{project}")
                    if saved.ok:
                        snapshot = await saved.json()
                        pending_ids = {row["id"] for row in snapshot["document"]["store"].values()
                                       if row["typeName"] == "shape" and row.get("type") == "generator"
                                       and row.get("meta", {}).get("job", {}).get("uncertain") is True}
                        if pending_ids:
                            break
                    await asyncio.sleep(0.15)
                assert len(pending_ids) == 1, "pending holder did not reach project storage"
                checkpoint, = store.list_runs(chat_id=state["chat"], status="paused")
                pending, = checkpoint["state"]["paid"].values()
                assert pending["status"] == "unknown" and pending["protected_handoff"] is True
                assert pending["price"] is None

                await page.reload()
                await page.wait_for_function("() => Boolean(window.__caEditor)")
                new_project = await page.evaluate("() => new URL(location.href).searchParams.get('project')")

                assert new_project == project
                await expect(page.locator('.ca-gen-card[data-pending="true"]')).to_have_count(1)
                await expect(page.locator('.tl-shape[data-shape-type="image"] img')).to_have_count(0)
                assert set(await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                    .filter(row => row.meta?.job?.uncertain).map(row => row.id)""")) == pending_ids
                await page.evaluate("() => window.__caEditor.zoomToFit({ animation: { duration: 0 } })")
                await page.get_by_title("历史对话").click()
                history = page.locator(".ca-history .ca-history__item")
                await expect(history).to_have_count(1)
                await history.first.click()
                restored = page.locator('.ca-run[data-key="error:paid_unconfirmed"]')
                await expect(restored).to_be_visible()
                await expect(restored.get_by_text("结果待确认", exact=True)).to_be_visible()
                await expect(restored.locator(".ca-panel__primary")).to_have_count(0)
                await page.screenshot(path=out / "04-reopened-pending.jpg", quality=85, animations="disabled")
                before = (state["n"], len(state["mcp"]), len(mock_ws["submits"]), len(gen_ledger.failures()))
                blocked = []
                for lang in ("zh", "en"):
                    continued = await page.request.post(
                        f"/comfyart/bot/runs/{checkpoint['id']}/continue", data={"lang": lang})
                    refusal = await continued.json()
                    assert continued.status == 409 and refusal["code"] == "paid_unconfirmed"
                    blocked.append({"locale": lang, "status": continued.status, "code": refusal["code"],
                                    "message": refusal["error"]})
                assert before == (state["n"], len(state["mcp"]), len(mock_ws["submits"]), len(gen_ledger.failures()))
                assert store.get_run(checkpoint["id"])["state"]["paid"] == checkpoint["state"]["paid"]
                canvas_result.update(reopened_pending_holders=1, restored_history_card=True,
                                     visible_continue_actions=0, manual_continue=blocked,
                                     new_model_calls=0, new_mcp_calls=0, new_supplier_posts=0)


            else:
                assert response.status == 200
                (model, payload), = mock_ws["submits"]
                assert model == MODEL and exact["input"] == payload
                await expect(images).to_have_count(1)
            (out / "receipt.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
        except Exception:
            await page.evaluate("() => { window.__caEditor?.zoomToFit({ animation: { duration: 0 } }) }")
            await page.screenshot(path=out / "diagnostic.jpg", quality=85, animations="disabled")
            (out / "diagnostic.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
            raise
        finally:
            await browser.close()
