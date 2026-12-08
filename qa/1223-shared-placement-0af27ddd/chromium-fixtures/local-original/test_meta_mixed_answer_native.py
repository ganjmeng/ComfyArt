"""Exercise ordinary ask_user batched with explicit quote_plan or implicit generate."""
import json
import os
from pathlib import Path
import re

from playwright.async_api import async_playwright
import pytest

from test_a_class_fullapp_e2e_911 import (
    _bind_open_project, _calls, _last_tool_json, _reply, _wait, local_agent, ws_forward,
)
from test_meta_phase_native import app_url, mock_ws, BRIEF, SKILL, TEXT, check_loopback

OUT = Path(os.environ["META_EVIDENCE"])
PROMPT = "AEROBREW Mini staged engineering board request"


@pytest.mark.parametrize("paid_tool", ["quote_plan", "generate_image"])
async def test_mixed_placement_answer_defers_paid_preparation(app_url, mock_ws, local_agent, ws_forward, paid_tool):
    _provider, state = local_agent
    expected_defer = os.environ.get("META_EXPECT_DEFERRED") == "1"
    handled = []
    generation = {"skill": SKILL, "stage": 2, "ratio": "4:5", "count": 1, "prompt": PROMPT, "model": TEXT}
    quote = {"steps": [{"tool": "generate_image", "text": PROMPT, "arguments": generation}]}
    shots = OUT / paid_tool
    shots.mkdir(parents=True, exist_ok=True)

    def respond(messages, step):
        if step == 0:
            return _calls(("skill", {"action": "read", "name": SKILL}))
        if step == 1:
            ask = {"prompt": "主要投放在哪些位置？（可多选）", "options": [
                {"id": "A", "label": "Feed 4:5"}, {"id": "B", "label": "Story 9:16"}], "allow_other": True}
            output = _calls(("ask_user", ask), (paid_tool, quote if paid_tool == "quote_plan" else generation))
            return output
        if step == 2 and expected_defer:
            assert _last_tool_json(messages, "selected")["selected"] == ["A"]
            assert _last_tool_json(messages, "reason")["reason"] == "awaiting_user_answer"
            assert len(mock_ws["quotes"]) == len(mock_ws["submits"]) == 0
            handled.append("deferred_with_verified_answer")
            return _calls(("quote_plan", quote))
        return _reply("已取消本地工程报价。")

    state["respond"] = respond
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")
        await context.route("**/*", lambda r: r.continue_() if check_loopback(r.request.url) else r.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        await page.goto(app_url)
        await page.get_by_test_id("rail-skills").click()
        tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
        await tile.scroll_into_view_if_needed()
        await tile.hover()
        await tile.get_by_test_id("skills-card-try").click()
        await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
        await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
        await _bind_open_project(page)
        composer = page.locator(".ca-composer__input")
        await composer.fill(BRIEF)
        await composer.press("Enter")
        dock = page.get_by_test_id("question-dock")
        choice = dock.locator(".ca-q__opt").filter(has_text="Feed 4:5")
        await choice.wait_for(timeout=15000)
        assert len(mock_ws["quotes"]) == len(mock_ws["submits"]) == 0
        card = page.get_by_test_id("chat-inline-planquote")
        assert await card.count() == 0
        await choice.click()
        await page.screenshot(path=shots/"human-placement-before-approval.jpg", type="jpeg", quality=85)
        await dock.locator(".ca-q__submit").click()
        await card.wait_for(timeout=15000)
        expected = "16:9" if expected_defer else "4:5"
        assert len(mock_ws["quotes"]) == 1
        priced = mock_ws["quotes"][0]["input"]["aspect_ratio"]
        assert priced == expected
        assert bool(handled) == expected_defer
        assert not mock_ws["submits"] and not mock_ws["uploads"]
        await page.screenshot(path=shots/"visible-quote.jpg", type="jpeg", quality=85)
        async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as cancelled:
            await card.get_by_test_id("chat-inline-confirm-cancel").click()
        response = await cancelled.value
        assert response.status == 202 and response.request.post_data_json["selected"] == ["cancel"]
        assert await _wait(lambda: state["result"] is not None, timeout=8)
        assert len(mock_ws["quotes"]) == 1 and len(mock_ws["submits"]) == 0
        await browser.close()
    (shots/"receipt.json").write_text(json.dumps({
        "product_head": os.environ["META_HEAD"], "mixed_model_request": ["ask_user", paid_tool],
        "selected_human": "Feed 4:5", "selection_options_multi": True,
        "provider_prices_before_human_answer": 0,
        "model_received_defer_before_resending": bool(handled),
        "provider_price_calls": len(mock_ws["quotes"]), "visible_quote_routed_ratio": priced,
        "native_answers": mock_ws["answer_requests"], "visible_cancellation": 202,
        "provider_submits": 0, "external_usd": 0,
        "scope": "Independent engineering quote only. Product anchor/ref prerequisite is proven in the separate staged fixture.",
    }, ensure_ascii=False, indent=2)+"\n")


async def test_prepared_ratio_change_cannot_spend_old_confirmation(app_url, mock_ws, local_agent, ws_forward):
    _provider, state = local_agent
    safe = os.environ.get("META_EXPECT_SCOPE_GUARD") == "1"
    previous_draft = os.environ.get("META_EXPECT_PREVIOUS_DRAFT") == "1"
    assert not (safe and previous_draft)
    generation = {"skill": SKILL, "stage": 3, "ratio": "4:5", "count": 1, "prompt": PROMPT, "model": TEXT}
    quote = {"steps": [{"tool": "generate_image", "text": PROMPT, "arguments": generation}]}
    ask = {"prompt": "主要投放在哪些位置？（可多选）", "options": [
        {"id": "A", "label": "Feed 4:5"}, {"id": "B", "label": "Story 9:16"}], "allow_other": True}
    shots = OUT / "stale-approved"
    shots.mkdir(parents=True, exist_ok=True)
    recovered = []

    def respond(messages, step):
        if step == 0:
            return _calls(("skill", {"action": "read", "name": SKILL}))
        if step == 1:
            return _calls(("ask_user", ask))
        if step == 2:
            assert _last_tool_json(messages, "selected")["selected"] == ["A"]
            return _calls(("quote_plan", quote))
        if step == 3:
            assert _last_tool_json(messages, "start")["start"] is True
            return _calls(("ask_user", {**ask, "prompt": "仍要用原投放位置吗？"}))
        if step == 4:
            assert _last_tool_json(messages, "selected")["selected"] == ["B"]
            return _calls(("generate_image", generation))
        recovered.extend(str(m.get("content") or "") for m in messages[-1:] if m.get("role") == "tool")
        return _reply("已验证旧报价处理。")

    state["respond"] = respond
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")
        await context.route("**/*", lambda r: r.continue_() if check_loopback(r.request.url) else r.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        await page.goto(app_url)
        await page.get_by_test_id("rail-skills").click()
        tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
        await tile.scroll_into_view_if_needed()
        await tile.hover()
        await tile.get_by_test_id("skills-card-try").click()
        await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
        await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
        await _bind_open_project(page)
        composer = page.locator(".ca-composer__input")
        await composer.fill(BRIEF)
        await composer.press("Enter")
        dock = page.get_by_test_id("question-dock")
        choice = dock.locator(".ca-q__opt").filter(has_text="Feed 4:5")
        await choice.click(timeout=15000)
        await dock.locator(".ca-q__submit").click()
        card = page.get_by_test_id("chat-inline-planquote")
        await card.wait_for(timeout=15000)
        assert len(mock_ws["quotes"]) == 1 and mock_ws["quotes"][0]["input"]["aspect_ratio"] == "4:5"
        assert not mock_ws["submits"]
        await page.screenshot(path=shots/"older-feed-quote.jpg", type="jpeg", quality=85)
        await card.get_by_test_id("chat-inline-confirm-ok").click()
        await dock.get_by_text("仍要用原投放位置吗？").wait_for(timeout=15000)
        assert not mock_ws["submits"]
        await dock.locator(".ca-q__opt").filter(has_text="Story 9:16").click()
        await dock.locator(".ca-q__submit").click()
        assert await _wait(lambda: recovered, timeout=15)
        if not safe:
            assert await _wait(lambda: len(mock_ws["submits"]) == 1, timeout=15)
        expected_prices = [{"aspect_ratio": "4:5", "price_usd": 0.09}]
        if not safe and not previous_draft:
            expected_prices.append({"aspect_ratio": "9:16", "price_usd": 0.17})
        assert mock_ws["price_receipts"] == expected_prices
        submits = [body.get("aspect_ratio") for _, body in mock_ws["submits"]]
        expected_aspect = "4:5" if previous_draft else "9:16"
        assert submits == ([] if safe else [expected_aspect])
        assert len(mock_ws["approvals"]) == 1
        await page.screenshot(path=shots/"story-answer-after-older-approval.jpg", type="jpeg", quality=85)
        await browser.close()
    (shots/"receipt.json").write_text(json.dumps({
        "product_head": os.environ["META_HEAD"], "planned_tool_arguments": generation,
        "human_answers": ["Feed 4:5", "Story 9:16"], "native_answers": mock_ws["answer_requests"],
        "old_user_approved_quote": {"aspect_ratio": "4:5", "price_usd": 0.09},
        "provider_price_receipts": mock_ws["price_receipts"], "supplier_submitted_aspects": submits,
        "planner_recovery_tool_result": recovered, "provider_external_submits": 0, "external_usd": 0,
        "scoped_guard_expected": safe,
        "previous_public_draft_control": previous_draft,
    }, ensure_ascii=False, indent=2)+"\n")
