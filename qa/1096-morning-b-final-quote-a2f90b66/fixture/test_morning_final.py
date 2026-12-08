"""Native Morning Isle direction B, exact reference, one quote, and native Cancel."""
from decimal import Decimal
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit
from xml.etree.ElementTree import parse

from PIL import Image, ImageChops
from aiohttp import web
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import bot_turns, chat_store, providers
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from continuation import (ANSWERS, BOARD_ORIGINAL_SHA, BOARD_PIXELS, BOARD_RECEIPT_SHA, BOARD_SHA, BRIEF, B_CANVAS_SHA,
                          B_PAID_SHA, B_RECEIPT_SHA, FINAL_PIXELS, LOVART_SHA, MODEL, PINS, PROMPT, SKILL, STAGE_TITLES,
                          TIER, direction_card, native_plan)
from price_only import balance, install
from server import PromptServer
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text


MODE = os.environ["MORNING_FINAL_MODE"]
OFFICIAL = MODE == "official"
FILE = "morning-isle-approved-b-board.png"


def digest(data):
    return sha256(data).hexdigest()


def checked_file(path, expected):
    raw = path.read_bytes()
    assert digest(raw) == expected
    return raw


def source_board():
    archive = Path(os.environ["MORNING_FINAL_ARCHIVE"])
    run = archive / "qa/1096-morning-isle-abc-visible-ink-a2f90b66"
    reconstructed = run / "replay"
    paid = run / "B/live"
    board = checked_file(reconstructed / "native-paste-merged.png", BOARD_SHA)
    recon = json.loads(checked_file(reconstructed / "replay-receipt.json", BOARD_RECEIPT_SHA))
    receipt = json.loads(checked_file(paid / "live-inpaint-receipt.json", B_RECEIPT_SHA))
    checked_file(paid / "supplier-crop-result.png", B_PAID_SHA)
    isolated = checked_file(paid / "canvas-paste-final.png", B_CANVAS_SHA)
    lovart = checked_file(archive / "911/banner-design-director/lovart/originals/turn2-01.png", LOVART_SHA)
    assert recon["merged_sha256"] == BOARD_SHA and recon["source_sha256"] == receipt["source_sha256"] == BOARD_ORIGINAL_SHA
    assert recon["scope_complete"] and recon["changed_pixels_outside_union"] == 0 and receipt["verified"]
    [role] = [row for row in recon["roles"] if row["role"] == "B"]
    assert role["paid_provider_sha256"] == receipt["provider_crop"]["sha256"] == B_PAID_SHA
    assert role["exact_isolated_canvas_sha256"] == receipt["canvas_paste_sha256"] == B_CANVAS_SHA
    x, y, w, h = (role["box"][key] for key in ("x", "y", "w", "h"))
    assert 780 <= y < y + h < 1568
    # Verify all pixels in the selected center panel, including the paid bottle label, against its isolated repair.
    region = (0, 780, BOARD_PIXELS[0], 1568)
    with Image.open(io.BytesIO(board)) as merged, Image.open(io.BytesIO(isolated)) as b_image:
        assert merged.format == "PNG" and merged.size == b_image.size == BOARD_PIXELS
        assert ImageChops.difference(merged.convert("RGB").crop(region), b_image.convert("RGB").crop(region)).getbbox() is None
    with Image.open(io.BytesIO(lovart)) as reference:
        assert reference.size == (1344, 2016)
    return board, {"merged_board_sha256": BOARD_SHA, "board_original_sha256": BOARD_ORIGINAL_SHA,
                   "board_receipt_sha256": BOARD_RECEIPT_SHA, "selected_label_receipt_sha256": B_RECEIPT_SHA,
                   "selected_label_provider_sha256": B_PAID_SHA, "isolated_b_canvas_sha256": B_CANVAS_SHA,
                   "unchanged_b_panel_test_region": list(region), "lovart_stage_one_sha256": LOVART_SHA,
                   "lovart_final_observed": False, "frozen_intake_answers": ANSWERS, "selected_b_paid_region": [x,y,w,h]}


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    base_handle = web.Application._handle

    async def fixture_balance(app, request):
        if request.method == "GET" and request.path == "/api/v3/balance":
            return web.json_response({"code": 200, "data": {"balance": "10.00"}})
        return await base_handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", fixture_balance)
    models = {item["model_id"]: item for item in host.MODELS}
    models[MODEL] = host.FIXTURE[MODEL]
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"][MODEL] = 0.09
        yield state


def quote_blocks(chat_id):
    return [block for message in chat_store.list_messages(chat_id) for block in message.get("blocks", [])
            if block.get("kind") == "plan_quote"]


async def native_shapes(page):
    return await page.evaluate("""() => {
      const editor = window.__caEditor;
      return editor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
        const asset = editor.getAsset(s.props.assetId);
        return {shape:s.id, asset:asset.id, pixels:[asset.props.w,asset.props.h], src:asset.props.src};
      });
    }""")


async def test_morning_isle_21x9_final_cancel(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ["MORNING_FINAL_OUT"])
    assert MODE in {"dry", "official"} and (os.environ.get("GATE") == "1") != OFFICIAL
    assert not OFFICIAL or os.environ.get("SONA_AUTH_FILE")
    actual = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert dict(zip(("head", "tree", "dist"), actual, strict=True)) == {k: v for k, v in PINS.items() if k != "main"}
    assert subprocess.check_output(["git", "merge-base", "HEAD", PINS["main"]], text=True).strip() == PINS["main"]
    board, provenance = source_board()
    if OFFICIAL:
        replay = Path(os.environ["MORNING_FINAL_DRY"])
        dry = json.loads(replay.read_bytes())
        [suite] = parse(replay.with_name("browser.xml")).getroot().findall("testsuite")
        assert suite.get("tests") == "1" and all(suite.get(k) == "0" for k in ("failures", "errors", "skipped"))
        assert dry["verified"] and dry["pins"] == PINS and dry["source"] == provenance and dry["tier"] == TIER
        assert dry["mode"] == "dry" and dry["supplier_uploads"] == dry["supplier_submits"] == 0
        provenance["offline_native_receipt_sha256"] = digest(replay.read_bytes())
    fence, attempts, denied = install(monkeypatch, out, Path(os.environ["MORNING_FINAL_MARKER"]), OFFICIAL)
    opening = await balance()
    provider, state = local_agent
    state["respond"] = native_plan(state)
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    origin = urlsplit(app_url)
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)
    actual_request = LocalLlmProvider._request_json.__get__(provider)
    scripted_request = provider._request_json

    async def loopback_mcp(session, method, uri, **kwargs):
        target = urlsplit(uri)
        if target.path != "/comfyart/mcp":
            return await scripted_request(session, method, uri, **kwargs)
        assert (target.scheme, target.hostname, target.port) == (origin.scheme, origin.hostname, origin.port)
        return await actual_request(session, method, uri, **kwargs)

    monkeypatch.setattr(provider, "_request_json", loopback_mcp)
    calls, quotes, terminal = [], [], []
    real_tool = LocalLlmProvider._mcp_call_tool.__get__(provider)
    real_quote = provider._quote_steps
    broadcast = bot_turns.broadcast

    async def track_tool(session, endpoint, name, args):
        calls.append(name)
        return await real_tool(session, endpoint, name, args)

    async def track_quote(*args, **kwargs):
        quote = await real_quote(*args, **kwargs)
        if quote is not None:
            quotes.append(quote)
        return quote

    def track_completion(event, payload):
        if event == "turn_done":
            terminal.append(payload)
        return broadcast(event, payload)

    monkeypatch.setattr(provider, "_mcp_call_tool", track_tool)
    monkeypatch.setattr(provider, "_quote_steps", track_quote)
    monkeypatch.setattr(bot_turns, "broadcast", track_completion)
    evidence = {"verified": False, "mode": MODE, "pins": PINS, "source": provenance, "model": MODEL, "tier": TIER,
                "expected_final_pixels": list(FINAL_PIXELS), "brief_sha256": digest(BRIEF.encode()),
                "prompt_sha256": digest(PROMPT.encode()), "direction": "B", "isolated_qa_choice": True}
    browser_rejected, browser_assets, browser_answers = [], [], []
    authorized = {"phase": "direction", "ask_id": None}

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")

        async def browser_fence(route):
            request = route.request
            address = urlsplit(request.url)
            if address.scheme in {"https", "http"} and address.hostname != "127.0.0.1":
                if address.hostname == "raw.githubusercontent.com" and request.method == "GET" and request.resource_type in {"image", "media"}:
                    browser_assets.append(request.resource_type)
                else:
                    browser_rejected.append("unexpected browser traffic")
                return await route.abort()
            if request.method == "POST" and address.path.endswith("/wavespeed/run"):
                browser_rejected.append("browser tried to generate")
                return await route.abort()
            if request.method == "POST" and address.path.endswith("/answer"):
                phase = authorized["phase"]
                if phase == "direction" and not browser_answers and request.post_data_json.get("selected") == ["B"]:
                    browser_answers.append("B")
                elif (phase == "cancel" and browser_answers == ["B"] and request.post_data_json.get("selected") == ["cancel"]
                      and address.path.endswith(f"/{authorized['ask_id']}/answer")):
                    browser_answers.append("cancel")
                else:
                    browser_rejected.append("unexpected native answer")
                    return await route.abort()
            return await route.continue_()

        await context.route("**/*", browser_fence)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda sock: ws_forward.append(sock))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        mask = [page.get_by_test_id("ws-balance")]
        try:
            await page.goto(app_url + "?view=skills")
            wall = page.get_by_test_id("skills-wall")
            tile = wall.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=10000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
            await _bind_open_project(page)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(
                {"name": FILE, "mimeType": "image/png", "buffer": board})
            await page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip").wait_for(timeout=12000)
            [source] = await native_shapes(page)
            assert source["pixels"] == list(BOARD_PIXELS)
            saved = await page.request.get(urljoin(app_url, source["src"]))
            assert saved.ok and await saved.body() == board
            state["board"] = source
            await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }")
            await page.wait_for_function("""id => {
              const image=document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`);
              return image?.complete && image.naturalWidth > 0;
            }""", arg=source["shape"], timeout=12000)
            await page.screenshot(path=str(out / "01-exact-approved-b-board.png"), mask=mask, mask_color="#ffffff")
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as posted:
                await _send_text(page, BRIEF)
            sent = await posted.value
            [sent_ref] = sent.request.post_data_json["refs"]
            assert sent.status == 200 and sent_ref["id"] == source["shape"] and sent_ref["src"] == source["src"]
            assert sent.request.post_data_json["text"] == BRIEF
            question = page.locator('[data-testid="question-dock"] .ca-q')
            await question.wait_for(timeout=22000)
            assert not await question.locator(".ca-q__opt[data-on], .ca-q__rec").count()
            assert await question.locator(".ca-q__submit").is_disabled()
            card_spec = direction_card(source)
            options = question.locator("button.ca-q__opt")
            actual_labels = await options.all_inner_texts()
            assert len(actual_labels) == len(card_spec["options"]) == 4
            assert all(option["label"] in actual for option, actual in zip(card_spec["options"], actual_labels, strict=True))
            assert not attempts and not quote_blocks(state["chat"]) and not mock_ws["submits"]
            await question.screenshot(path=str(out / "02-native-direction-unselected.png"))
            choice = options.nth(1)
            assert card_spec["options"][1]["label"] in await choice.inner_text()
            await choice.click()
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as posted:
                await question.locator(".ca-q__submit").click()
            direction = await posted.value
            assert direction.status == 202 and direction.request.post_data_json["selected"] == ["B"]
            quote_row = await _wait(lambda: next((q for q in quote_blocks(state["chat"]) if q["status"] == "pending"), None), timeout=25)
            assert quote_row, terminal
            card = page.get_by_test_id("chat-inline-planquote")
            await card.wait_for(timeout=8000)
            assert await card.count() == 1 and STAGE_TITLES[1] in await card.inner_text()
            [computed] = quotes
            [line] = computed.lines
            [wire] = fence.prices
            amount = Decimal(wire["amount_usd"])
            assert quote_row["price_state"] == computed.price_state == line.source == "quote" and not line.unpriced and line.units == 1
            assert wire["http"] == 200 and wire["model"] == MODEL and wire["parameters"] == TIER and attempts == ["price"]
            assert Decimal(str(computed.total)) == Decimal(str(line.amount)) == amount
            assert not await question.count() and not mock_ws["submits"] and await native_shapes(page) == [source]
            [planned] = [step for step in state["fixture_trace"] if step["tool"] == "quote_plan"]
            proposal = planned["arguments"]["steps"][0]["arguments"]
            assert proposal["refs"] == [source["shape"]] and proposal["ref_modes"] == ["content"] and proposal["stage"] == 2
            evidence.update(native_quote=quote_row, price=wire, quote_total_usd=str(amount), native_input=source,
                            supplier_price_requests=len(attempts), native_direction_http=direction.status)
            await card.screenshot(path=str(out / "03-native-final-21x9-quote.png"))
            await page.screenshot(path=str(out / "04-board-and-native-final-quote.png"), mask=mask, mask_color="#ffffff")
            authorized.update(phase="cancel", ask_id=quote_row["ask_id"])
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(f"/{quote_row['ask_id']}/answer")) as posted:
                await card.get_by_test_id("chat-inline-confirm-cancel").click()
            answered = await posted.value
            assert answered.status == 202 and answered.request.post_data_json["selected"] == ["cancel"]
            done = await _wait(lambda: terminal[-1] if terminal else None, timeout=25)
            assert done and done["run"]["stop"]["code"] == "user_stop:quote_declined", terminal
            closing = await balance()
            assert opening == closing and len(quote_blocks(state["chat"])) == 1
            assert browser_answers == ["B", "cancel"] and not any((denied, browser_rejected, fence.blocked, mock_ws["submits"]))
            assert not any(tool in calls for tool in ("generate_image", "wait_generation"))
            assert all(usage["kind"] == "llm_tokens" for usage in store.list_usage_events())
            assert await native_shapes(page) == [source]
            after_cancel = await page.request.get(urljoin(app_url, source["src"]))
            assert after_cancel.ok and await after_cancel.body() == board
            await page.screenshot(path=str(out / "05-cancel-kept-paid-board.png"), mask=mask, mask_color="#ffffff")
            evidence.update(verified=True, native_starts=0, supplier_uploads=0, supplier_submits=0, wallet_delta_usd="0",
                            external_cost_usd="0", final_generated=False, native_cancel_http=answered.status,
                            after_cancel_canvas_sha256=digest(await after_cancel.body()))
        finally:
            evidence.update(browser_answers=browser_answers, browser_rejected=browser_rejected, supplier_rejected=denied,
                            blocked_asset_count=len(browser_assets), mcp_tools=calls, planner_trace=state["fixture_trace"],
                            terminal=terminal, price_attempts=len(attempts))
            (out / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, default=str, indent=2) + "\n")
            if not evidence["verified"]:
                await page.screenshot(path=str(out / "diagnostic.png"), mask=mask, mask_color="#ffffff")
            _cancel_asks(state.get("chat") or "")
            await browser.close()
