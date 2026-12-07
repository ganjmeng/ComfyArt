"""Test a real planner and pricing card through the native single-image studio workflow."""

from base64 import b64decode
from copy import deepcopy
from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import aiohttp
from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
from ComfyArt.api import auto_models, bot_asks, bot_media, bot_turns, mcp_commands, provider_admin, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.local_llm import LocalLlmProvider, planner_image_url
from loopback_fixture import local_app, mock_ws, ws_forward  # noqa: F401

OUT = Path(os.environ["PACKAGING_QA_OUT"])
PIN = json.loads(os.environ["PORTRAIT_PROBE_PIN"])
CASE = json.loads(Path(os.environ["PORTRAIT_PROBE_CASE"]).read_text())
SOURCE = Path(os.environ["PORTRAIT_PROBE_SOURCE"])
BROKER = os.environ["PORTRAIT_PROBE_BROKER"]
GRANT = os.environ["PORTRAIT_PROBE_GRANT"]
EDIT = "openai/gpt-image-2.6-sunburst/edit"
FULL_CAPTURE = CASE.get("capture") == "full"
TIER = "4k" if FULL_CAPTURE else "2k"
PAID = os.environ.get("PORTRAIT_PROBE_PAID") == "yes"
UPLOAD = "/api/v3/media/upload/binary"
SUBMIT = "/api/v3/" + EDIT
FILES_HOST = "d2h7xmz5gqybh9.cloudfront.net"
POLL = re.compile(r"/api/v3/predictions/[A-Za-z0-9_-]+/result\Z")
ALLOW = {
    "api.deepseek.com": ("deepseek", {("GET", "/models"), ("GET", "/v1/models"),
                                     ("POST", "/chat/completions"), ("POST", "/v1/chat/completions")}),
    "api.wavespeed.ai": ("wavespeed", {("GET", "/api/v3/models"), ("GET", "/api/v3/balance"),
                                      ("POST", "/api/v3/model/price")}),
}


@pytest.fixture
async def read_only_transport(monkeypatch, mock_ws):
    send = aiohttp.ClientSession._request
    audit = {"blocked": [], "approved": None}

    def approved_request(address, method, url):
        approval = audit["approved"]
        if not PAID or not approval or address.scheme != "https":
            return None
        media = address.netloc == "api.wavespeed.ai" and not address.query and (
            (method == "POST" and address.path in (UPLOAD, SUBMIT))
            or (method == "GET" and POLL.fullmatch(address.path))
        )
        is_cdn = method == "GET" and address.netloc == FILES_HOST
        if not media and not is_cdn:
            return None
        active = bot_turns.ACTIVE_TURNS.get(approval["chat"])
        blocks = shared.block_list(approval["chat"]) + (list(active.blocks) if active else [])
        started = any(block.get("kind") == "plan_quote" and block.get("ask_id") == approval["ask_id"]
                      and block.get("status") == "answered" and block.get("selected") == ["start"] for block in blocks)
        if not started:
            return None
        if is_cdn:
            reference = OUT / "provider-output-reference.json"
            if not reference.is_file() or json.loads(reference.read_text()).get("output_sha256") != sha256(str(url).encode()).hexdigest():
                return None
        grant = OUT / "approved-native-row.json"
        if not grant.is_file():
            record = {key: value for key, value in approval.items() if key != "chat"}
            tmp = grant.with_suffix(".tmp")
            tmp.write_text(json.dumps({**record, "selected": ["start"]}, indent=2) + "\n")
            tmp.replace(grant)
        return "/approved-output" if is_cdn else address.path

    async def route(session, method, url, *args, **kwargs):
        address = urlsplit(str(url))
        kwargs["allow_redirects"] = False
        target = ALLOW.get(address.netloc)
        method = method.upper()
        if target and address.scheme == "https" and (method, address.path) in target[1] and not address.query:
            url = f"http://127.0.0.1:{BROKER}/{target[0]}{address.path}"
            kwargs["headers"] = {**(kwargs.get("headers") or {}), "X-Probe-Grant": GRANT}
        elif (path := approved_request(address, method, url)) is not None:
            url = f"http://127.0.0.1:{BROKER}/wavespeed{path}"
            kwargs["headers"] = {**(kwargs.get("headers") or {}), "X-Probe-Grant": GRANT}
        elif address.hostname not in ("127.0.0.1", "localhost", "::1") or (
            method == "POST" and (address.path.startswith("/api/v3/") or address.path.endswith("/wavespeed/run"))
        ):
            audit["blocked"].append({"method": method, "host": address.hostname, "path": address.path})
            raise RuntimeError("Unconfirmed media or unrelated outbound destination")
        return await send(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", route)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "isolated-local-broker")
    monkeypatch.setenv("WAVESPEED_API_KEY", "isolated-local-broker")
    monkeypatch.setenv("WAVESPEED_BASE_URL", "https://api.wavespeed.ai")
    monkeypatch.setattr(wavespeed, "POLL_MIN", 2.0)
    return audit


def observe_product(monkeypatch, evidence, *, verified_original=None):
    mcp = LocalLlmProvider._mcp_call_tool
    quote = LocalLlmProvider._quote_steps
    quote_route = canvas.quote_route
    verified_placement = None

    async def mcp_observer(provider, session, endpoint, name, arguments):
        nonlocal verified_placement
        result = await mcp(provider, session, endpoint, name, arguments)
        tool = name.rsplit("__", 1)[-1]
        if tool == "wait_generation":
            response = json.loads(result[0])
            for row in response.get("results", []):
                if row.get("placed") and row.get("generation_succeeded"):
                    evidence["placement_receipts"].append(row)
                    raw_file = OUT / "provider-original.bin"
                    task_file = OUT / "provider-task.json"
                    if verified_original or (PAID and raw_file.is_file() and task_file.is_file()):
                        [output] = row["urls"]
                        output_url = urljoin(endpoint, output)
                        assert urlsplit(output_url).netloc == urlsplit(endpoint).netloc
                        assert urlsplit(output_url).hostname == "127.0.0.1"
                        if verified_original:
                            task, raw = verified_original
                        else:
                            task = json.loads(task_file.read_text())["task"]
                            raw = raw_file.read_bytes()
                        assert f"ws_{task[:12]}_0." in output
                        async with session.get(output_url) as served:
                            assert served.ok and await served.read() == raw
                        evidence["downloaded_canvas_original"] = {"sha256": sha256(raw).hexdigest(), "task": task, "bytes": len(raw)}
                        [shape] = row["shapes"]
                        assert not verified_placement or verified_placement == (endpoint, shape)
                        verified_placement = (endpoint, shape)
        if tool == "view_canvas" and verified_placement and result[1]:
            placed_endpoint, placed_shape = verified_placement
            if endpoint == placed_endpoint and arguments.get("ids") == [placed_shape]:
                [preview] = result[1]
                encoded = planner_image_url(preview).split(",", 1)[1]
                digest = sha256(b64decode(encoded, validate=True)).hexdigest()
                media = OUT / "frozen-planner-images.json"
                data = json.loads(media.read_text())
                # Bound the official replay to one positively identified preview.
                if not evidence.get("generated_inline_sha256"):
                    data["allowed_inline_sha256"] = sorted(set(data["allowed_inline_sha256"] + [digest]))
                    tmp = media.with_suffix(".tmp")
                    tmp.write_text(json.dumps(data) + "\n")
                    tmp.replace(media)
                    evidence["generated_inline_sha256"] = [digest]
                    evidence["preview_shape"] = placed_shape
        if tool == "portrait_studio_plan":
            response = json.loads(result[0])
            evidence["native_plans"].append({
                "shots_argument": arguments.get("shots"),
                "status": response.get("status"),
                "slots": response.get("slots"),
                "submitted": response.get("submitted"),
                "charged": response.get("charged"),
            })
        return result

    async def quote_observer(provider, steps, *args, **kwargs):
        response = await quote(provider, steps, *args, **kwargs)
        if response is not None and any(step.get("arguments", {}).get("skill") == CASE["skill"] for step in steps):
            evidence["priced_plans"].append({
                "steps": deepcopy(steps),
                "currency": response.currency,
                "total": response.total,
                "lines": [{"text": line.text, "units": line.units, "usd": line.amount, "source": line.source} for line in response.lines],
            })
        return response

    def route_observer(action, arguments, *args, **kwargs):
        result = quote_route(action, arguments, *args, **kwargs)
        if result and action == "generate_image" and arguments.get("skill") == CASE["skill"]:
            model, effective = result
            evidence["resolved_price_inputs"].append({
                "model": model,
                "shot": arguments.get("shot"),
                "ratio": effective.get("ratio"),
                "resolution": effective.get("resolution"),
                "width": effective.get("width"),
                "height": effective.get("height"),
                "images": effective.get("images"),
                "effective_prompt": effective.get("prompt"),
            })
        return result

    monkeypatch.setattr(LocalLlmProvider, "_mcp_call_tool", mcp_observer)
    monkeypatch.setattr(LocalLlmProvider, "_quote_steps", quote_observer)
    monkeypatch.setattr(canvas, "quote_route", route_observer)


def preserves_prompt(prompt):
    def has(pattern):
        return bool(re.search(pattern, prompt, re.I))
    return {
        "both_knees": has(r"both knees|双膝"),
        "mid_calf": has(r"mid[- ]calf|小腿中段"),
        "excludes_shoes": has(r"shoe|鞋"),
        "left_shoulder": has(r"left shoulder|左肩"),
        "bag_and_strap": has(r"bag|肩包|包身") and has(r"strap|包带|肩带"),
        "olive_pattern": has(r"olive|橄榄") and has(r"pattern|花纹"),
        "warm_neutral": has(r"warm.{0,25}neutral|暖中性|暖灰"),
        "retains_original_layers": has(r"black knit|黑针织") and has(r"white.{0,35}(sleeve|shirt|inner layer)|白色.{0,18}(长袖|内搭)"),
    }


def full_capture_prompt(prompt):
    def has(pattern):
        return bool(re.search(pattern, prompt, re.I))
    return {
        "full_body": has(r"full[ -](body|length)|head.to.toe|全身"),
        "legs_separate": has(r"not crossed|uncrossed|legs? (?:slightly )?apart|双腿.{0,20}(?:分开|不交叠)|shoulder.width"),
        "knees": has(r"both knee(?:s| contours?| outlines?)|双膝"),
        "shoes": has(r"shoes?|footwear|鞋"),
        "studio_floor": has(r"floor|ground|棚地|地面"),
        "bag_and_strap": has(r"bag|肩包") and has(r"strap|包带|肩带"),
        "left_shoulder": has(r"left shoulder|左肩"),
    }


async def test_fresh_single_role_official_quote(local_app, mock_ws, ws_forward, read_only_transport, monkeypatch):
    assert subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == [
        PIN[field] for field in ("head", "tree", "dist")]
    raw = SOURCE.read_bytes()
    assert sha256(raw).hexdigest() == CASE["source_sha256"]
    planner_copy = b64decode(bot_media.planner_jpeg(raw)["data"])
    sent_copy = b64decode(bot_media.planner_jpeg(planner_copy)["data"])
    (OUT / "frozen-planner-images.json").write_text(json.dumps({
        "source_sha256": CASE["source_sha256"],
        "allowed_inline_sha256": sorted({sha256(image).hexdigest() for image in (planner_copy, sent_copy)}),
    }))
    shared.write_settings(**{
        "bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True, "llm_mode": "official", "llm_provider": "deepseek",
        "agent-credits-usd": 2, "agent-budget-loop": True, "memory-enabled": False, "proactive-memory": False,
        "proactive-skills": False, "proactive-review": False,
    })
    assert provider_admin.llm_route().get("adapter") == "deepseek_official"
    if FULL_CAPTURE:
        routing = json.loads(Path(wavespeed.CURATED).read_text())
        routing["features"]["image_edit"]["default"] = EDIT
        isolated = OUT / "isolated-curated.json"
        isolated.write_text(json.dumps(routing))
        monkeypatch.setattr(wavespeed, "CURATED", str(isolated))
        assert wavespeed.load_config()["features"]["image_edit"]["default"] == EDIT
        table = json.loads(auto_models.TABLE.read_text())
        table["features"]["image_edit"]["categories"] = []
        comparator_table = OUT / "isolated-auto-models.json"
        comparator_table.write_text(json.dumps(table))
        monkeypatch.setattr(auto_models, "TABLE", comparator_table)
        assert not auto_models.load_table()["image_edit"]["categories"]

    evidence = {
        "pins": PIN, "brief": CASE["brief"], "source_sha256": CASE["source_sha256"], "browser_posts": [],
        "native_plans": [], "priced_plans": [], "resolved_price_inputs": [], "placement_receipts": [],
        "mode": "one_approved_paid_role" if PAID else "quote_only",
    }
    observe_product(monkeypatch, evidence)
    chat = None
    broadcast = bot_turns.broadcast

    def observe_terminal(event, payload):
        if event == "turn_done" and chat and payload.get("chat_id") == chat:
            evidence["terminal"] = {"status": payload.get("status"), "error": payload.get("error"), "run": payload.get("run"),
                                    "self_check": payload.get("self_check")}
        return broadcast(event, payload)

    monkeypatch.setattr(bot_turns, "broadcast", observe_terminal)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        if not PAID:
            await context.route(re.compile(r"/wavespeed/run(?:\?|$)"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        posts = re.compile(r"/(?:send|answer|continue|upload/image|wavespeed/run)$")
        def observe_request(request):
            if request.method != "POST" or not urlsplit(request.url).path.endswith("/wavespeed/run"):
                return
            inputs = request.post_data_json or {}
            evidence.setdefault("browser_generation_inputs", []).append({
                "keys": sorted(inputs),
                "model": inputs.get("model"), "feature": inputs.get("feature"),
                "width": inputs.get("width"), "height": inputs.get("height"),
                "resolution": inputs.get("resolution"), "ratio": inputs.get("ratio"),
                "prompt_sha256": sha256(str(inputs.get("prompt") or "").strip().encode()).hexdigest(),
                "approved_model": inputs.get("approved_model"),
            })
        page.on("request", observe_request)
        page.on("response", lambda response: evidence["browser_posts"].append(
            {"path": urlsplit(response.url).path.rsplit("/", 1)[-1], "status": response.status}
        ) if response.request.method == "POST" and posts.search(urlsplit(response.url).path) else None)
        try:
            await page.goto(local_app)
            if FULL_CAPTURE:
                await page.get_by_test_id("rail-new").click()
                await expect(page.locator(".ca-composer__input")).to_be_visible(timeout=15000)
                prefs = urljoin(page.url, "/api/comfyart/wavespeed/confirm")
                saved = await page.request.put(prefs, data={"confirm_credits": 0})
                assert saved.ok and (await saved.json())["confirm_credits"] == 0
                checked = await page.request.get(prefs)
                assert checked.ok and (await checked.json())["confirm_credits"] == 0
                evidence["confirmation_credits"] = 0
                evidence["isolation_default_image_edit"] = EDIT
                evidence["isolation_image_edit_auto_categories"] = "disabled_to_hold_model_constant"
                await expect(page.locator('[data-testid="composer-skill-chip"]')).to_have_count(0)
            else:
                await page.get_by_test_id("rail-skills").click()
                tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{CASE["skill"]}"]')
                await tile.scroll_into_view_if_needed()
                await tile.hover()
                await tile.get_by_test_id("skills-card-try").click()
                await expect(page.get_by_test_id("composer-skill-chip")).to_be_visible(timeout=15000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(SOURCE))
            await expect(page.get_by_test_id("user-ref-chip")).to_be_visible(timeout=15000)
            [original] = await shared.canvas_images(page)
            served = await page.request.get(urljoin(page.url, original["src"]))
            assert served.ok and await served.body() == raw
            evidence["source"] = {"id": original["id"], "pixels": original["pixels"], "bytes": len(raw)}
            composer = page.locator(".ca-composer__input")
            await composer.fill(CASE["brief"])
            async with page.expect_response(lambda response: response.request.method == "POST" and response.url.endswith("/send")) as receipt:
                await composer.press("Enter")
            sent = await receipt.value
            body = sent.request.post_data_json
            chat = urlsplit(sent.url).path.split("/")[-2]
            assert sent.ok and body["text"] == CASE["brief"] and [ref["id"] for ref in body["refs"]] == [original["id"]]
            evidence["send_reference_ids"] = [ref["id"] for ref in body["refs"]]
            assert await shared._wait(
                lambda: shared.pending_quote(chat) or evidence.get("terminal") or any(
                    block.get("kind") == "question" and block.get("status") == "pending" for block in shared.block_list(chat)
                ), timeout=160,
            ), "Neither a pending native card nor quote arrived"
            pending = shared.pending_quote(chat)
            if not pending:
                assert not evidence.get("terminal"), evidence.get("terminal")
                dock = await shared.wait_dock(page, timeout=12000)
                evidence["unexpected_intake"] = await shared.read_page(dock)
                await page.screenshot(path=str(OUT / "01-extra-intake.png"))
                raise AssertionError("The planner reopened an already specified intake choice")
            [pending] = pending
            evidence["native_quote"] = {"price_state": pending["price_state"], "lines": pending["lines"]}
            quote = page.get_by_test_id("chat-inline-planquote")
            await expect(quote).to_be_visible(timeout=15000)
            await page.screenshot(path=str(OUT / "01-official-single-quote.png"))
            await quote.screenshot(path=str(OUT / "02-single-quote-card.png"))

            if not FULL_CAPTURE:
                [plan] = [item for item in evidence["native_plans"] if item["status"] == "planned"]
            [priced] = evidence["priced_plans"]
            [step] = priced["steps"]
            [line] = priced["lines"]
            [visible_line] = pending["lines"]
            routed = evidence["resolved_price_inputs"][-1]
            evidence["visible_line_count"] = await quote.locator(".ca-keys__row:not(.ca-plan__head)").count()
            prompt = routed["effective_prompt"] or ""
            if FULL_CAPTURE:
                evidence["visual_prompt_checks"] = full_capture_prompt(prompt)
            else:
                evidence["visual_prompt_checks"] = preserves_prompt(prompt)
            if CASE.get("require_reframed_capture"):
                evidence["visual_prompt_checks"]["camera_pulled_back"] = bool(re.search(
                    r"camera.{0,32}(back|further|farther)|pulled back|(?:摄影机|机位).{0,16}(?:后移|拉远)", prompt, re.I))
                evidence["visual_prompt_checks"]["knees_not_overlapping"] = bool(re.search(
                    r"legs? (?:slightly )?apart|not crossed|uncrossed|双腿.{0,16}(?:分开|不交叠)", prompt, re.I))
            calls = [json.loads(row) for row in (OUT / "provider-requests.jsonl").read_text().splitlines()]
            exact_prices = [row for row in calls if row["provider"] == "wavespeed" and row["path"] == "/api/v3/model/price" and row["http"] == 200]
            evidence["balance_usd"] = next((row["balance_usd"] for row in calls if row.get("balance_usd") is not None), None)
            args = step["arguments"]
            if FULL_CAPTURE:
                assert not args.get("skill") and not evidence["native_plans"]
                assert (routed["width"], routed["height"]) == (3072, 4096), routed
            else:
                assert plan["shots_argument"] in ("three_quarter", ["three_quarter"])
                assert plan["slots"] == [{"slot": 1, "shot": "three_quarter"}]
                assert plan["submitted"] is False and plan["charged"] is False
                assert args["shot"] == "three_quarter"
                assert "七分身" in visible_line["text"]
            assert args["count"] == 1
            assert args["refs"] == [original["id"]] and args["ref_modes"] == ["content"]
            assert routed["model"] == EDIT and routed["resolution"] == TIER and routed["ratio"] == "3:4"
            assert line["source"] == "quote" and line["units"] == 1 and pending["price_state"] == "quote"
            assert evidence["visible_line_count"] == 1
            assert exact_prices and math.isclose(line["usd"], exact_prices[-1]["usd"], abs_tol=1e-8)
            if FULL_CAPTURE:
                assert all(row["quality"] in (None, "medium") for row in exact_prices), exact_prices
                assert all(math.isclose(row["usd"], 0.1755, abs_tol=1e-8) for row in exact_prices), exact_prices
            assert all(evidence["visual_prompt_checks"].values()), evidence["visual_prompt_checks"]
            assert any(row["provider"] == "deepseek" and row["method"] == "POST" and row["http"] == 200 and row.get("usage") for row in calls)

            if PAID:
                await deliver_one(page, chat, quote, pending, routed, original, line, read_only_transport, evidence)
            else:
                async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(f"/{pending['ask_id']}/answer")) as receipt:
                    await quote.get_by_test_id("chat-inline-confirm-cancel").click()
                cancel = await receipt.value
                assert cancel.status == 202 and cancel.request.post_data_json.get("selected") == ["cancel"]
                evidence["native_cancel"] = {"status": 202, "selected": ["cancel"]}
                assert len(await shared.canvas_images(page)) == 1
            assert not mock_ws["submits"] and not mock_ws["uploads"] and not mock_ws["quotes"]
            assert all((row["method"], row["host"], row["path"]) == ("GET", "llm.wavespeed.ai", "/v1/models")
                       for row in read_only_transport["blocked"]), read_only_transport["blocked"]
            evidence["passed"] = True
        finally:
            evidence["blocked_requests"] = read_only_transport["blocked"]
            evidence["mock_supplier_counts"] = {key: len(mock_ws[key]) for key in ("quotes", "uploads", "submits")}
            shared.save("evidence.json", evidence)
            try:
                if not evidence.get("passed"):
                    await page.screenshot(path=str(OUT / "diagnostic.png"), timeout=5000, mask=[page.get_by_test_id("ws-balance")], mask_color="#fff")
            finally:
                if chat and (active := bot_turns.ACTIVE_TURNS.get(chat)):
                    active.handle.stop_requested = True
                    bot_asks.cancel_chat_asks(chat)
                    await shared._wait(lambda: chat not in bot_turns.ACTIVE_TURNS, timeout=4)
                await browser.close()


async def wallet_balance():
    async with aiohttp.ClientSession() as session:
        async with session.get("https://api.wavespeed.ai/api/v3/balance") as response:
            assert response.ok
            return (await response.json())["data"]["balance"]


async def deliver_one(page, chat, quote, pending, routed, original, line, transport, evidence):
    balance_before = await wallet_balance()
    evidence["wallet_before_usd"] = balance_before
    assert balance_before >= line["usd"], "Current WaveSpeed wallet does not cover the native approved line"
    approved = {
        "chat": chat,
        "ask_id": pending["ask_id"],
        "model": EDIT,
        "shot": "full_capture" if FULL_CAPTURE else "three_quarter",
        "source_sha256": CASE["source_sha256"],
        "prompt_sha256": sha256(routed["effective_prompt"].encode()).hexdigest(),
        "quoted_usd": line["usd"],
    }
    transport["approved"] = approved
    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(f"/{pending['ask_id']}/answer")) as reply:
        await quote.get_by_test_id("chat-inline-confirm-ok").click()
    native = await reply.value
    assert native.status == 202 and native.request.post_data_json.get("selected") == ["start"]
    evidence["native_start"] = {"ask_id": pending["ask_id"], "status": 202, "selected": ["start"]}
    assert await shared._wait(lambda: evidence.get("terminal"), timeout=420), "No terminal event, preserve any accepted task"
    terminal = evidence["terminal"]
    check = terminal.get("self_check") or {}
    assert (check.get("expected"), check.get("generated"), check.get("placed"), check.get("missing")) == (1, 1, 1, 0), check
    original_receipt = json.loads((OUT / "provider-original-receipt.json").read_text())
    task = json.loads((OUT / "provider-task.json").read_text())["task"]
    assert original_receipt["task"] == task
    original_data = (OUT / "provider-original.bin").read_bytes()
    with Image.open(io.BytesIO(original_data)) as img:
        img.load()
        size = list(img.size)
        format_name = img.format
    assert .74 <= size[0] / size[1] <= .76
    assert 3800 <= size[1] <= 4900 if FULL_CAPTURE else 1950 <= size[1] <= 2400
    [placed] = [item for item in await shared.canvas_images(page) if item["id"] != original["id"]]
    assert placed["pixels"] == size and any(placed["id"] in row.get("shapes", []) for row in evidence["placement_receipts"])
    delivered = await page.request.get(urljoin(page.url, placed["src"]))
    assert delivered.ok and await delivered.body() == original_data
    digest = sha256(original_data).hexdigest()
    assert original_receipt["sha256"] == digest
    evidence["provider_original"] = {"task": task, "bytes": len(original_data), "sha256": digest, "pixels": size, "format": format_name}
    evidence["canvas_delivery"] = {"shape": placed["id"], "pixels": placed["pixels"], "sha256": digest}
    balance_after = await wallet_balance()
    evidence["wallet_after_usd"] = balance_after
    evidence["wallet_delta_usd"] = round(balance_before - balance_after, 8)
    await page.screenshot(path=str(OUT / "03-paid-native-canvas.png"), mask=[page.get_by_test_id("ws-balance")], mask_color="#fff")
    wire = [json.loads(row) for row in (OUT / "provider-requests.jsonl").read_text().splitlines()]
    assert sum(row.get("kind") == "media_upload" for row in wire) == 1
    assert sum(row.get("kind") == "generation_submit" for row in wire) == 1
    assert sum(block.get("kind") == "plan_quote" for block in shared.block_list(chat)) == 1
    assert terminal["status"] == "done", terminal
    if FULL_CAPTURE:
        assert evidence.get("generated_inline_sha256"), "Expected preview of the verified result shape"
