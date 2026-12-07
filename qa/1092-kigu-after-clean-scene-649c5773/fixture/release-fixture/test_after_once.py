"""Drive the frozen KIGU first stage through native HTTP/MCP and a loopback-only one-shot fence."""

from decimal import Decimal
from io import BytesIO
from PIL import Image
import json
import os
from hashlib import sha256
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import pytest
from aiohttp import web
from playwright.async_api import async_playwright

import case_fixture as frozen
import test_e2e_comment_edit as host
from ComfyArt.api import bot_turns, gen_ledger, providers
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from one_image_fence import OneImageFence
import quote_only
from released_one_image import ReleasedOneImage
from seedream_receipt import verify as verified_quote
from server import PromptServer
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_before_after_replay import active_quote, mock_ws as baseline_mock_ws, quote_blocks, render_canvas, snapshot
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text


DONE = "已交付翻新后基准图。翻新前派生及最终静态对比尚未生成。"


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    original = web.Application._handle
    scenario = json.loads(Path(__file__).with_name("scenario.json").read_bytes())
    [model] = [row for row in host.FIXTURE.values() if row["model_id"] == scenario["model"]]
    if all(row["model_id"] != scenario["model"] for row in host.MODELS):
        monkeypatch.setattr(host, "MODELS", [*host.MODELS, model])
    fixture = {}
    with BytesIO() as buffer:
        Image.new("RGB", (2048, 2048), (183, 149, 106)).save(buffer, format="JPEG", quality=80)
        jpeg = buffer.getvalue()

    simulated_jpeg = os.environ["KIGU_AFTER_MODE"] == "simulate-release"

    async def mock_balance(app, request):
        if simulated_jpeg and request.method == "GET":
            if request.path == "/api/v3/predictions/task1/result":
                url = str(request.url.with_path("/cdn/kigu-mock-after.jpg").with_query(None))
                return web.json_response({"code": 200, "data": {"id": "task1", "status": "completed", "outputs": [url]}})
            if request.path == "/cdn/kigu-mock-after.jpg":
                return web.Response(body=jpeg, content_type="image/jpeg")
        if request.method == "GET" and request.path == "/api/v3/balance":
            balance_usd = 10
            if simulated_jpeg and fixture.get("submits"):
                [(model, _)] = fixture["submits"]
                balance_usd = float(Decimal(10) - Decimal(str(fixture["price"][model])))
            return web.json_response({"code": 200, "data": {"balance": balance_usd}})
        return await original(app, request)

    monkeypatch.setattr(web.Application, "_handle", mock_balance)
    mock_server = host.mock_ws if simulated_jpeg else baseline_mock_ws
    async for state in mock_server.__wrapped__(monkeypatch, fresh_user_dir):
        fixture = state
        fixture["price"][scenario["model"]] = 0.04
        if simulated_jpeg:
            fixture.update(uploads={}, fixture_sha256=[sha256(jpeg).hexdigest()])
        yield state


async def after_intake(page, app_url, out, provider):
    await page.goto(app_url + "?view=skills")
    wall = page.get_by_test_id("skills-wall")
    await wall.wait_for(timeout=12000)
    tile = wall.locator(f'[data-testid="skills-wall-card"][data-skill="{frozen.SKILL}"]')
    await tile.scroll_into_view_if_needed()
    await tile.hover()
    await tile.get_by_test_id("skills-card-try").click()
    await page.get_by_test_id("composer-skill-chip").wait_for(timeout=10000)
    await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
    assert not await page.get_by_test_id("skill-run-dialog").count()
    await _bind_open_project(page)
    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as posted:
        await _send_text(page, frozen.BRIEF)
    sent = await posted.value
    body = sent.request.post_data_json
    assert sent.status == 200 and body["text"] == frozen.BRIEF and body["refs"] == []
    assert body.get("skill") and not body.get("preset")
    question = page.locator('[data-testid="question-dock"] .ca-q')
    await question.wait_for(timeout=24000)
    for spec in frozen.QUESTIONS:
        block = question.locator(".ca-q__block").filter(has_text=spec["prompt"])
        if not await block.count():
            await question.locator(".ca-q__submit").click()
        await block.wait_for(timeout=6000)
        await block.evaluate("node => node.scrollIntoView({block:'nearest',behavior:'instant'})")
        assert not await block.locator(".ca-q__opt[data-on], .ca-q__rec").count()
        [letter] = frozen.ANSWERS[spec["id"]]["selected"]
        index = ord(letter) - ord("A")
        options = block.locator("button.ca-q__opt")
        assert await options.count() == len(spec["options"])
        assert spec["options"][index]["label"] in await options.nth(index).inner_text()
        await options.nth(index).click()
        assert await block.locator(".ca-q__opt[data-on] .ca-q__letter").all_inner_texts() == [letter]
        assert not provider["quotes"] and not provider["submits"] and not provider["uploads"]
    await question.screenshot(path=str(out / "01-native-intake.png"))
    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as answered:
        await question.locator(".ca-q__submit").click()
    response = await answered.value
    answers = response.request.post_data_json["answers"]
    assert response.status == 202 and answers == frozen.ANSWERS
    return body, answers


async def test_kigu_after_once(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ["KIGU_AFTER_OUT"])
    mode = os.environ["KIGU_AFTER_MODE"]
    assert mode in {"simulate-release", "live-once"}
    released = mode in {"simulate-release", "live-once"}
    live = mode == "live-once"
    delay = 105 if mode == "delayed" else 0
    official = mode == "cancel-official"
    cancel_fenced = mode in {"cancel-fenced", "cancel-official"}
    raw_scenario = Path(__file__).with_name("scenario.json").read_bytes()
    scenario = json.loads(raw_scenario)
    scenario_sha = sha256(raw_scenario).hexdigest()
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert dict(zip(("head", "tree", "dist"), pins, strict=True)) == scenario["pins"]
    assert sha256(frozen.BRIEF.encode()).hexdigest() == scenario["brief_sha256"]
    assert sha256(scenario["prompt"].encode()).hexdigest() == scenario["prompt_sha256"]
    monkeypatch.setattr(frozen, "PROMPTS", [scenario["prompt"], *frozen.PROMPTS[1:]])
    assert list(frozen.SIZES[0]) == scenario["pixels"] and frozen.ANSWERS == scenario["intake_answers"]
    monkeypatch.setattr(frozen, "NAMES", [scenario["role"]])
    monkeypatch.setattr(frozen, "RESULT", DONE)
    provider, state = local_agent
    state["respond"] = frozen.scripted(state, selected_model=scenario["model"])

    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_mcp_call_tool", LocalLlmProvider._mcp_call_tool.__get__(provider))
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    origin = urlsplit(app_url)
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)
    real_request = LocalLlmProvider._request_json.__get__(provider)
    scripted_request = provider._request_json
    mcp, terminal, quoted = [], [], []
    original_broadcast = bot_turns.broadcast
    original_quote = provider._quote_steps

    async def native_request(session, verb, url, **kwargs):
        target = urlsplit(url)
        if target.path != "/comfyart/mcp":
            return await scripted_request(session, verb, url, **kwargs)
        assert target.hostname == "127.0.0.1" and target.port == origin.port
        output = await real_request(session, verb, url, **kwargs)
        request = kwargs["json_body"]
        mcp.append({"method": request["method"], "tool": request.get("params", {}).get("name"),
                    "error": output.get("error") or (output.get("result") or {}).get("isError")})
        return output

    async def record_quote(steps, *args, **kwargs):
        result = await original_quote(steps, *args, **kwargs)
        if result:
            quoted.append((steps, result))
        return result

    def track(event, payload):
        if event == "turn_done":
            terminal.append(dict(payload))
        return original_broadcast(event, payload)

    monkeypatch.setattr(provider, "_request_json", native_request)
    monkeypatch.setattr(provider, "_quote_steps", record_quote)
    monkeypatch.setattr(bot_turns, "broadcast", track)
    browser_jobs, browser_rejected, native_starts, browser_external_blocks = [], [], [], []
    if released:
        prior_quote = verified_quote(Path(os.environ["KIGU_RELEASE_QUOTE"]), scenario)
        assert not live or os.environ["KIGU_LIVE_APPROVED"] == "yes"
        if not live:
            mock_ws["price"][scenario["model"]] = float(prior_quote["amount_usd"])
        fence = ReleasedOneImage(
            monkeypatch, out, scenario, prior_quote, mock_ws, live=live,
            marker=Path(os.environ["KIGU_RELEASE_MARKER"]), maximum=Decimal(os.environ["KIGU_MAX_USD"]),
            proxy=os.environ.get("HTTPS_PROXY"),
        )
        fence.opening = await fence.balance()
    elif cancel_fenced:
        quote_transport, price_attempts, fallback_blocks = quote_only.install(
            monkeypatch, out, scenario, scenario_sha, official=official
        )
        opening = await quote_only.balance()
    else:
        fence = OneImageFence(monkeypatch, out, scenario, delay_seconds=delay)
    receipt = {"verified": False, "mode": mode, "pins": scenario["pins"], "stage": 1, "role": scenario["role"],
               "scenario_sha256": scenario_sha, "model": scenario["model"], "tier": scenario["tier"],
               "prompt_sha256": scenario["prompt_sha256"], "brief_sha256": scenario["brief_sha256"],
               "actual_external_cost_usd": None if live else 0, "payable_amount_usd": None,
               "external_requests": None if official or live else 0}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900},
                                            locale="zh-CN", service_workers="block")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        if cancel_fenced:
            async def browser_boundary(route):
                request = route.request
                address = urlsplit(request.url)
                blocked = None
                if request.method == "POST":
                    if address.path.endswith("/wavespeed/run"):
                        blocked = "wavespeed/run"
                    elif address.path.endswith("/answer") and request.post_data_json.get("selected") == ["start"]:
                        blocked = "native_start"
                if blocked:
                    browser_jobs.append(blocked)
                    await route.abort()
                elif address.scheme in {"http", "https"} and address.hostname != "127.0.0.1":
                    await route.abort()
                else:
                    await route.continue_()

            await context.route("**/*", browser_boundary)
        elif released:
            async def paid_native_boundary(route):
                request = route.request
                address = urlsplit(request.url)
                if address.scheme in {"http", "https"} and address.hostname != "127.0.0.1":
                    browser_external_blocks.append("blocked")
                    await route.abort()
                    return
                if request.method == "POST" and address.path.endswith("/answer"):
                    if request.post_data_json.get("selected") == ["start"]:
                        expected = fence.release and f"/{fence.release['ask_id']}/answer"
                        if native_starts or not expected or not address.path.endswith(expected):
                            browser_rejected.append("unbound_start")
                            await route.abort()
                            return
                        native_starts.append("accepted_start_request")
                if request.method == "POST" and address.path.endswith("/wavespeed/run"):
                    inputs = request.post_data_json["inputs"]
                    permitted = (
                        len(native_starts) == 1 and fence.confirmation == fence.release["ask_id"]
                        and not browser_jobs and inputs.get("confirmed") is True
                        and inputs.get("feature") == "text_to_image" and inputs.get("model") == scenario["model"]
                        and (inputs.get("width"), inputs.get("height")) == tuple(scenario["pixels"])
                        and not any(inputs.get(key) for key in ("image", "images", "refs", "base", "mask"))
                        and sha256(inputs.get("prompt", "").encode()).hexdigest() == scenario["prompt_sha256"]
                    )
                    if not permitted:
                        browser_rejected.append("unbound_native_generation")
                        await route.abort()
                        return
                    browser_jobs.append("accepted_generation_request")
                await route.continue_()

            await context.route("**/*", paid_native_boundary)
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            sent, answers = await after_intake(page, app_url, out, mock_ws)
            receipt.update(intake_answers=answers, source_count=len(sent["refs"]))
            pending, card = await active_quote(page, state["chat"], set())
            assert pending["price_state"] == "quote" and pending["status"] == "pending"
            assert not mock_ws["submits"] and not mock_ws["uploads"] and await snapshot(page) == []
            [(steps, quote)] = quoted
            [step], [line] = steps, quote.lines
            assert step["tool"] == "generate_image" and step["text"] == scenario["role"]
            assert line.units == 1 and line.source == "quote" and quote.ask and not line.unpriced
            assert pending["lines"][0]["text"] == line.text
            assert line.text.startswith(scenario["role"]) and "Bytedance" in line.text
            args = step["arguments"]
            assert args["prompt"] == frozen.PROMPTS[0] and args["count"] == 1 and args["ratio"] == "1:1"
            assert args["model"] == scenario["model"] and (args["width"], args["height"]) == (2048, 2048)
            assert not any(args.get(key) for key in ("image", "images", "refs", "ref_modes", "base"))
            wire_quote = {"model_id": scenario["model"], "input": scenario["tier"]}
            assert mock_ws["quotes"] == ([] if official else [wire_quote])
            if cancel_fenced:
                [supplier_quote] = quote_transport.prices
                assert supplier_quote["http"] == 200 and supplier_quote["model"] == scenario["model"]
                assert supplier_quote["parameters"] == scenario["tier"] and price_attempts == ["price"]
                numeric_price = Decimal(supplier_quote["amount_usd"])
                assert numeric_price == Decimal(str(quote.total)) == Decimal(str(line.amount))
                receipt.update(supplier_mode="official" if official else "dry", official_price=official,
                               expected_model=scenario["model"], expected_price_input=scenario["tier"],
                               quote_total_usd=str(numeric_price), uploaded_refs=len(sent["refs"]))
            else:
                receipt["loopback_quote_amount_usd"] = quote.total
            receipt["native_quote"] = pending
            await card.screenshot(path=str(out / "02-native-quote.png"))
            if released:
                assert Decimal(str(quote.total)) == fence.amount
                await fence.await_release(pending)
            action = "cancel" if mode.startswith("cancel") else "start"
            button = "chat-inline-confirm-cancel" if action == "cancel" else "chat-inline-confirm-ok"
            async with page.expect_response(lambda r: r.request.method == "POST" and
                                            r.url.endswith(f"/{pending['ask_id']}/answer")) as answered:
                await card.get_by_test_id(button).click()
            response = await answered.value
            assert response.status == 202 and response.request.post_data_json["selected"] == [action]
            receipt.update(native_action=action, native_action_http=response.status)
            assert await _wait(lambda: terminal, timeout=300 if live else delay + 30)
            [result] = terminal
            assert len(quote_blocks(state["chat"])) == 1 and len(quoted) == 1 and not mock_ws["uploads"]
            await card.wait_for(state="hidden", timeout=8000)
            receipt["stage_two_quotes"] = 0
            if action == "cancel":
                assert result["run"]["stop"]["code"] == "user_stop:quote_declined" and not mock_ws["submits"]
                if cancel_fenced:
                    assert not browser_jobs and not quote_transport.blocked and not fallback_blocks
                    delta = opening - await quote_only.balance()
                    assert delta == 0
                    receipt.update(wallet_delta_usd=str(delta.normalize()),
                                   cancel={"ask_id": pending["ask_id"], "http": response.status, "selected": ["cancel"]})
                else:
                    assert fence.confirmation is None and not fence.marker.exists()
                assert await snapshot(page) == []
                # The fixture planner can log a token estimate, but no media usage may exist.
                assert all(row["kind"] == "llm_tokens" for row in store.list_usage_events())
                receipt.update(verified=True, supplier_submits=0, supplier_uploads=0, canvas_images=0, native_starts=0,
                               confirmed_job_posts=0)
                await page.screenshot(path=str(out / "03-native-cancelled.png"),
                                      mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")
                return
            assert result["status"] == "done" and result["self_check"]["placed"] == 1
            assert result["self_check"]["missing"] == 0 and fence.confirmation == pending["ask_id"]
            assert len(mock_ws["submits"]) == 1 and fence.marker.is_file()
            [placed] = state["placed"]
            [image] = await snapshot(page)
            measured = fence.original["pixels"] if released else scenario["pixels"]
            assert placed["shape_id"] == image["shape"] and image["pixels"] == measured
            [decoded] = await render_canvas(page, [image])
            assert decoded["pixels"] == measured
            response = await page.request.get(urljoin(app_url, image["src"]))
            assert response.ok
            data = await response.body()
            canvas_sha = sha256(data).hexdigest()
            assert canvas_sha == fence.original["sha256"]
            if not live:
                assert canvas_sha == mock_ws["fixture_sha256"][0]
            assert len(data) == fence.original["bytes"]
            if released:
                assert response.headers["content-type"].split(";", 1)[0] == fence.original["content_type"]
                extension = fence.original["filename"].rsplit(".", 1)[-1]
                with (out / f"canvas-original.{extension}").open("xb") as output:
                    output.write(data)
                assert fence.price_count == 2 and not browser_rejected
                assert len(native_starts) == len(browser_jobs) == 1
                usage_rows = store.list_usage_events(run_id=f"ws:{fence.task}")
                [usage] = [row for row in usage_rows if row["kind"] == "paid_call"]
                ledger = gen_ledger.run(fence.task)
                assert ledger["status"] == "completed" and Decimal(str(ledger["quoted_usd"])) == fence.amount
                assert usage["status"] == "done" and Decimal(str(usage["amount_usd"])) == fence.amount
                delta = fence.opening - await fence.balance()
                assert delta == fence.amount
                receipt.update(
                    task=fence.task, ask_id=fence.confirmation, supplier_price_requests=fence.price_count,
                    official_quote_sha256=prior_quote["sha256"],
                    reference_receipt_sha256=prior_quote["sha256"],
                    payable_amount_usd=str(fence.amount) if live else None, usage_usd=str(usage["amount_usd"]),
                    wallet_delta_usd=str(delta), actual_external_cost_usd=str(delta) if live else 0,
                    requested_pixels=scenario["pixels"], delivered_pixels=measured,
                    physical_dimensions_match=measured == scenario["pixels"], billing_is_local_simulation=not live,
                    visual_disposition=("review_real_after" if live else "loopback_pixels_verified")
                    if measured == scenario["pixels"] else "hold_physical_size_mismatch",
                )
            seen_marker = fence.marker.read_bytes()
            with pytest.raises(FileExistsError):
                fence.reserve()
            assert fence.marker.read_bytes() == seen_marker and len(mock_ws["submits"]) == 1
            assert [row["tool"] for row in mcp if row["tool"] in {"generate_image", "wait_generation"}] == [
                "generate_image", "wait_generation"]
            if delay:
                [observed] = [item for item in fence.audit if item["event"] == "result_wait_completed"]
                renewals = [item for item in fence.audit if item["event"] == "lease_renewal"]
                assert observed["seconds_waited"] >= delay > 60
                assert any(item["held"] and item["seconds_since_result_wait"] >= 60 for item in renewals)
                receipt.update(wait_seconds=observed["seconds_waited"], lease_seconds=60, lease_renewals=renewals)
            receipt.update(verified=True, supplier_submits=1, supplier_uploads=0, canvas_images=1, native_starts=1,
                           canvas_sha256=canvas_sha, supplier_fixture=fence.original,
                           duplicate_reservation_blocked=True, supplier_and_canvas_pixels=measured)
            await page.screenshot(path=str(out / "03-native-after-anchor.png"),
                                  mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")
        finally:
            if cancel_fenced:
                receipt.update(prices=quote_transport.prices, price_attempts=len(price_attempts), browser_jobs=browser_jobs,
                               supplier_blocked=quote_transport.blocked, fallback_blocks=fallback_blocks)
            else:
                receipt["transport"] = fence.audit
            if released:
                receipt.update(browser_jobs=browser_jobs, browser_rejected=browser_rejected,
                               non_loopback_browser_requests_blocked=len(browser_external_blocks))
            receipt.update(mcp=mcp, planner_trace=state.get("fixture_trace"), native_terminal=terminal,
                           local_usage=store.list_usage_events())
            (out / "evidence.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
            _cancel_asks(state.get("chat") or "")
            await browser.close()
