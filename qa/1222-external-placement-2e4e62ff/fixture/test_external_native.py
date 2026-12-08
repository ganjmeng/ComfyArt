"""A scripted external CLI request drives the actual Chromium price dialog and provider route."""
import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import bot_asks, bot_turns, chat_store, paid_handoff
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _reply, local_agent, ws_forward  # noqa: F401
from local_stage2_host import EDIT, MODEL, NAMES, REFS, REF_SHAS, SKILL, app_url, mock_ws, png  # noqa: F401


QUESTION = {"prompt": "主要投放在哪些位置？", "options": [
    {"id": "A", "label": "Feed 4:5"}, {"id": "B", "label": "Story 9:16"},
]}
JOB = {"skill": SKILL, "stage": 3, "count": 1, "ratio": "9:16", "model": MODEL,
       "prompt": "AEROBREW Mini final ad uses both attached content references in order.",
       "refs": ["loose:0", "loose:1"], "ref_modes": ["content", "content"]}


@pytest.mark.parametrize("case", ["equal", "cancel", "raise", "ref-locked", "placement-changed", "provider-503"])
async def test_external_content_native(app_url, mock_ws, local_agent, ws_forward, monkeypatch, case):
    output = Path(os.environ["MANUAL_QUOTE_OUT"]) / case
    output.mkdir()
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert (pins[0], pins[2]) == (os.environ["LOCAL_PINNED_HEAD"], os.environ["LOCAL_PINNED_DIST"])
    provider, planner = local_agent
    mock_ws["provider_503"] = case == "provider-503"
    # Keep a real assistant turn alive while the externally authenticated HTTP request runs.
    # No external planner process or vendor is invoked by this test.
    halt = asyncio.Event()
    actual_request = provider._request_json

    async def stall_after_question(session, method, url, **kwargs):
        if str(url).endswith("/chat/completions") and planner["n"] >= 1:
            await halt.wait()
        return await actual_request(session, method, url, **kwargs)

    monkeypatch.setattr(provider, "_request_json", stall_after_question)
    planner["respond"] = lambda _messages, n: _calls(("ask_user", QUESTION)) if n == 0 else _reply("本机回放结束。")
    browser_requests = []
    bound_sources = []
    actual_preview = paid_handoff.preview_browser

    def record_preview(key, user, inputs, route):
        result = actual_preview(key, user, inputs, route)
        if result:
            bound_sources.append([seal.digest for seal in result.references])
        return result

    monkeypatch.setattr(paid_handoff, "preview_browser", record_preview)

    def receipt():
        return {
            "pins": pins, "case": case, "stage": 3, "initial_placement": "Feed 4:5",
            "expected_reference_sha256": REF_SHAS, "sealed_order": bound_sources,
            "application_requests": browser_requests, "supplier_quotes": mock_ws["quote_lines"],
            "supplier_uploads": [{key: val for key, val in item.items() if key != "url"}
                                 for item in mock_ws["uploads"]],
            "supplier_posts": len(mock_ws["submits"]), "supplier_polls": len(mock_ws["polls"]),
            "external_provider_requests": 0, "actual_spend_usd": "0",
        }

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block", base_url=app_url)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light');localStorage.setItem('comfyart.e2e','1')")
        jobs = []

        def capture(response):
            if response.request.method == "POST" and urlsplit(response.url).path.endswith("/wavespeed/run"):
                body = response.request.post_data_json
                inputs = body["inputs"]
                browser_requests.append({"status": response.status, "opaque_ticket": bool(body.get(paid_handoff.KEY)),
                                         "approved_amount": body.get("confirmed_quote_usd"),
                                         "confirmed": bool(inputs.get("confirmed")), "model": inputs.get("model"),
                                         "feature": inputs.get("feature"),
                                         "width": inputs.get("width"), "height": inputs.get("height"),
                                         "ref_count": len(inputs.get("images") or [])})

        page.on("response", capture)
        try:
            await page.goto(app_url)
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await _bind_open_project(page)
            await page.locator('.ca-composer input[type="file"][multiple]').first.set_input_files(
                [{"name": name, "mimeType": "image/png", "buffer": data} for name, data in zip(NAMES, REFS, strict=True)])
            await expect(page.locator('[data-testid="composer-capsule"][data-loose]')).to_have_count(2)
            await page.locator(".ca-composer__input").fill("外部工具回放测试。为 AEROBREW Mini 使用已提交的两张合成参考。")
            await page.locator(".ca-composer__input").press("Enter")
            dock = page.get_by_test_id("question-dock")
            await dock.locator(".ca-q__opt").filter(has_text="Feed 4:5").click(timeout=15000)
            await dock.locator(".ca-q__submit").click()
            await expect(dock.locator(".ca-q__submit")).to_have_count(0)
            chat_id = planner["chat"]
            state = bot_turns.ACTIVE_TURNS[chat_id]
            chat_store.update_chat(chat_id, run_mode="ask")
            params = f"?bot_chat={chat_id}&bot_turn={state.message_id}"

            async def external(method, arguments):
                return await page.evaluate("""async ({params, method, arguments: args}) => {
                    let response = await fetch('/api/comfyart/mcp' + params, {
                        method: 'POST', headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({jsonrpc: '2.0', id: method, method: 'tools/call',
                                             params: {name: method, arguments: args}})
                    })
                    return await response.json()
                }""", {"params": params, "method": method, "arguments": arguments})

            image = asyncio.create_task(external("generate_image", JOB))
            jobs.append(image)
            run = page.get_by_role("button", name="运行", exact=True)
            await expect(run).to_be_visible(timeout=10000)
            assert not browser_requests and not mock_ws["uploads"] and not mock_ws["submits"]
            await page.screenshot(path=output / "01-existing-run-approval.png", animations="disabled")
            await run.click()
            modal = page.get_by_test_id("confirm-dialog")
            await expect(modal).to_be_visible(timeout=10000)
            await expect(modal.get_by_test_id("confirm-desc")).to_contain_text("75")
            await page.screenshot(path=output / "02-existing-price-confirmation.png", animations="disabled")
            assert browser_requests == [{"status": 409, "opaque_ticket": True, "approved_amount": None,
                "confirmed": False, "model": EDIT, "feature": "image_edit", "width": 1638, "height": 2048, "ref_count": 2}]
            assert len(mock_ws["quote_lines"]) == 1 and not mock_ws["uploads"] and not mock_ws["submits"]
            assert bound_sources == [REF_SHAS]

            if case == "cancel":
                await modal.get_by_role("button", name="取消").click()
            else:
                if case == "raise":
                    mock_ws["price"][EDIT] = 1.20
                elif case == "ref-locked":
                    handoff, = [item for item in paid_handoff._pending.values() if item.browser_approval is not None]
                    handoff.references[0].path.write_bytes(png((288, 320), "Changed in QA", "#31470a"))
                elif case == "placement-changed":
                    newer = asyncio.create_task(external("ask_user", QUESTION))
                    jobs.append(newer)
                    for _ in range(100):
                        asks = [ask for ask in bot_asks.PENDING.values()
                                if ask.chat_id == chat_id and ask.spec.get("kind") == bot_asks.QUESTION_KIND]
                        if asks:
                            break
                        await asyncio.sleep(.05)
                    new_ask, = asks
                    answer = await context.request.post(f"/api/comfyart/bot/chats/{chat_id}/asks/{new_ask.id}/answer",
                                                       data={"selected": ["B"]})
                    assert answer.status == 202
                    assert not (await newer)["result"]["isError"]
                await modal.get_by_role("button", name=re.compile(r"^(继续生成|继续|确定|确认|生成|开始)$")).click()
            outcome = await asyncio.wait_for(image, 16)
            assert not outcome["result"]["isError"], outcome
            if case == "provider-503":
                await expect(modal.get_by_test_id("confirm-submission-status")).to_contain_text("结果待确认", timeout=8000)
                assert browser_requests[-1]["status"] == 502
                result = json.loads(outcome["result"]["content"][0]["text"])
                assert result["status"] == "unknown" and result["possibly_billed"] and result["fallback_blocked"]
                assert len(mock_ws["submits"]) == 1 and not mock_ws["polls"]
                assert [item["sha256"] for item in mock_ws["uploads"]] == REF_SHAS
                await expect(modal.get_by_role("button", name="继续生成")).to_be_disabled()
            else:
                await expect(modal).to_have_count(0)
            if case == "equal":
                assert browser_requests[-1]["status"] == 200 and browser_requests[-1]["approved_amount"] == .75
                assert len(mock_ws["submits"]) == 1
                submitted_model, payload = mock_ws["submits"][0]
                assert submitted_model == EDIT and mock_ws["quote_lines"][-1]["input"] == payload
                assert [item["sha256"] for item in mock_ws["uploads"]] == REF_SHAS
                result = json.loads(outcome["result"]["content"][0]["text"])
                assert result["ids"]
                assert result["provider_quote_usd"] == .75
            elif case != "provider-503":
                assert not mock_ws["submits"]
                if case == "cancel":
                    assert len(browser_requests) == 1 and not mock_ws["uploads"]
                else:
                    assert browser_requests[-1]["status"] == 400
                    assert [item["sha256"] for item in mock_ws["uploads"]] == (REF_SHAS if case == "raise" else [])
            await page.screenshot(path=output / "03-after-user-decision.png", animations="disabled")
            (output / "receipt.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
        except Exception:
            await page.screenshot(path=output / "diagnostic.png", animations="disabled")
            (output / "diagnostic.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
            raise
        finally:
            halt.set()
            for job in jobs:
                if not job.done():
                    job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            await browser.close()
