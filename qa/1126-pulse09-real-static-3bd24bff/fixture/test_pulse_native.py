"""Replay the frozen PULSE brief in the built app with a simulated supplier."""
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from aiohttp import web
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import bot_turns, chat_store, providers, wavespeed
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from pulse_transport import PINS, TIER, PulseOneStill, balance, install_quote_only, verify_cancel
from server import PromptServer
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _cancel_asks, _last_tool_json, _reply, _wait
from test_a_class_fullapp_e2e_911 import local_agent, ws_forward  # noqa: F401
import test_e2e_comment_edit as supplier
from test_e2e_comment_edit import app_url  # noqa: F401
from test_product_packaging_quote_e2e_959 import _send_text


SKILL = "motion-poster-generator"
MODEL = "openai/gpt-image-2.6-sunburst/text-to-image"
ROLE = "静态主视觉"
PIXELS = (1152, 2048)
BRIEF = "为独立电子音乐厂牌「PULSE 09」冬季演出季制作一张动态海报，主标题「PULSE 09 · WINTER LIVE」，副标题「2026.12.20 SHANGHAI」，冷调金属液态光影与高对比排版，适配竖版社媒宣发。"
PROMPT = "9:16 静态竖版海报。冷银液态金属形成弯曲尖刺与悬浮液滴，蓝色斜光勾勒轮廓，下方冷雾留出文字区。用粗窄高对比无衬线标题「PULSE 09 · WINTER LIVE」，另起一行冰蓝小字「2026.12.20 SHANGHAI」。画面只保留这两组文字，为静态主视觉保留完整清晰版式。"
INTAKE = (
    ("source", "这张动态海报需要先有一张静态主视觉，你希望怎么来？", ["我来先出静态主视觉", "我上传已有海报"]),
    ("format_duration", "竖版社媒的具体规格与时长？", ["9:16 · 约6秒", "9:16 · 约10秒", "4:5 · 约8秒"]),
    ("audio", "动态海报需要声音吗？", ["静音版本", "极轻低频氛围", "之后再决定"]),
)
MOTION = (
    ("title", "主标题「PULSE 09 · WINTER LIVE」与液态金属主体有前后遮挡，动态中标题应如何处理？",
     ["完全固定", "允许金属光泽扫过标题", "标题做入场动效", "不确定"]),
    ("metal", "液态金属主体是画面焦点，允许它动到什么程度？",
     ["仅光泽与反射流动", "允许液珠缓慢下落、冰棱微生长", "允许整体形体缓慢融流重塑", "不确定"]),
    ("background", "背景的冷雾、扫描线与胶片颗粒，要不要动？",
     ["保持静止", "允许极缓慢随呼吸节律浮动", "不确定"]),
)
ANSWERS = {key: {"selected": ["A"]} for key, _, _ in INTAKE}
ARCHIVE = Path(os.environ.get("PULSE_FROZEN_ARCHIVE", "/workspace/scratch/comfyart-911-frozen-evidence"))
SCENARIO = {"scenario": "pulse09-static", "pins": PINS, "stage": 1, "role": ROLE, "model": MODEL,
            "tier": TIER, "brief_sha256": sha256(BRIEF.encode()).hexdigest(),
            "prompt_sha256": sha256(PROMPT.encode()).hexdigest(), "intake_answers": ANSWERS}


def ask(questions):
    return {"questions": [
        {"id": key, "prompt": prompt, "allow_other": True,
         "options": [{"id": chr(65 + n), "label": label} for n, label in enumerate(options)]}
        for key, prompt, options in questions
    ]}


def frozen_source():
    receipt = json.loads((ARCHIVE / "qa/1126-pulse09-static-original/receipt.json").read_bytes())
    capture = receipt["lovart"]["original"]
    raw = (ARCHIVE / capture["path"]).read_bytes()
    assert receipt["frozen_brief"] == BRIEF
    assert list(receipt["frozen_answers"]) == list(ANSWERS)
    assert all(receipt["frozen_answers"][key] == "A " + options[0] for key, _, options in INTAKE)
    assert not receipt["lovart"]["motion_control_answers_submitted"]
    assert len(raw) == capture["bytes"] and sha256(raw).hexdigest() == capture["sha256"]
    with Image.open(BytesIO(raw)) as image:
        assert image.size == PIXELS and image.format == "PNG"
        image.verify()
    return capture


def recovered_source():
    receipt_path = os.environ.get("PULSE_RECOVERED_RECEIPT")
    if not receipt_path:
        return None
    path = Path(receipt_path)
    receipt = json.loads(path.read_bytes())
    assert receipt["supplier_status"] == "completed" and receipt["pins"] == PINS
    assert receipt["request_methods"] == ["GET"] and receipt["model"] == MODEL
    origin = receipt["supplier_original"]
    assert origin["filename"] in {"supplier-original.png", "supplier-original.jpg"}
    data = path.with_name(origin["filename"]).read_bytes()
    assert len(data) == origin["bytes"] and sha256(data).hexdigest() == origin["sha256"]
    with Image.open(BytesIO(data)) as image:
        assert image.format == origin["format"] and list(image.size) == origin["pixels"]
        image.verify()
    return receipt, data


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    [model] = [row for row in supplier.FIXTURE.values() if row["model_id"] == MODEL]
    models = {row["model_id"]: row for row in supplier.MODELS}
    models[MODEL] = model
    monkeypatch.setattr(supplier, "MODELS", list(models.values()))
    image = Image.new("RGB", PIXELS, (27, 39, 62))
    draw = ImageDraw.Draw(image)
    draw.text((60, 80), "PULSE 09 / SIMULATED SUPPLIER OUTPUT", fill="white")
    with BytesIO() as png:
        image.save(png, format="PNG")
        output = png.getvalue()
    recovery = recovered_source()
    if recovery:
        receipt, output = recovery
    monkeypatch.setattr(supplier, "RESULT", output)
    base_handle = web.Application._handle
    fixture = {}

    async def with_balance(app, request):
        if recovery and request.method == "GET" and request.path == "/cdn/out.png":
            mime = {"PNG": "image/png", "JPEG": "image/jpeg"}[receipt["supplier_original"]["format"]]
            return web.Response(body=output, content_type=mime)
        if request.method == "GET" and request.path == "/api/v3/balance":
            sold = len(fixture.get("submits", []))
            wallet = Decimal("10") - Decimal(str(fixture["price"][MODEL])) * sold
            return web.json_response({"code": 200, "data": {"balance": str(wallet)}})
        return await base_handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", with_balance)
    async for state in supplier.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        fixture = state
        state["price"][MODEL] = 0.09
        state["sha256"] = sha256(output).hexdigest()
        state["recovery"] = recovery[0] if recovery else None
        yield state


def calls(action, trace):
    def respond(messages, index):
        art = {"skill": SKILL, "prompt": PROMPT, "model": MODEL,
               "count": 1, "ratio": "9:16", "width": PIXELS[0], "height": PIXELS[1], "refs": []}
        script = {
            0: ("ask_user", ask(INTAKE)),
            1: ("update_plan", {"steps": [{"text": ROLE, "status": "active"}]}),
            2: ("quote_plan", {"steps": [{"text": ROLE, "tool": "generate_image", "arguments": art}]}),
            3: ("generate_image", art),
            5: ("update_plan", {"steps": [{"text": ROLE, "status": "done"}]}),
            6: ("ask_user", ask(MOTION)),
        }
        if index >= 3:
            assert action == "start", "Cancel must prevent every generation"
        if index == 7:
            return _reply("动效等待确认。")
        if index == 4:
            ids = _last_tool_json(messages, "ids")
            assert ids and len(ids["ids"]) == 1 and ids.get("submitted", True)
            script[index] = ("wait_generation", {"ids": ids["ids"]})
        if index == 5:
            waited = _last_tool_json(messages, "results")
            [result] = waited["results"]
            assert result["status"] == "done" and result["placed"] and len(result["shapes"]) == 1
        name, args = script[index]
        trace.append(name)
        answer = _calls((name, args))
        answer["choices"][0]["message"]["tool_calls"][0]["id"] = f"pulse-static-{index}"
        if index == 6:
            answer["choices"][0]["message"]["content"] = (
                "静态主视觉已交付。压平的画面若直接独立移动元素，会造成撕裂、标题变形或主体遮挡。"
            )
        return answer
    return respond


def quote_blocks(chat_id):
    return [block for msg in chat_store.list_messages(chat_id)
            for block in msg.get("blocks", []) if block.get("kind") == "plan_quote"]


async def current_images(page):
    return await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').map(s=>{
      const a=window.__caEditor.getAsset(s.props.assetId);
      return {shape:s.id, pixels:[a.props.w,a.props.h], src:a.props.src};
    })""")


async def assert_unclicked(card, questions, *, timeout=25000):
    await card.get_by_text(questions[0][1], exact=True).wait_for(timeout=timeout)
    assert await card.locator(".ca-q__block").count() == len(questions)
    assert not await card.locator(".ca-q__opt[data-on], .ca-q__rec").count()
    assert await card.locator(".ca-q__opt[data-other]").count() == len(questions)


@pytest.mark.parametrize("action", ["cancel", "start"])
async def test_pulse_native_boundary(app_url, mock_ws, local_agent, ws_forward, monkeypatch, action):
    root = Path(os.environ["PULSE_EVIDENCE"])
    out = root / action
    out.mkdir(parents=True)
    provenance = frozen_source()
    mode = os.environ.get("PULSE_MODE", "plain")
    official = mode in {"quote-official", "release-official"}
    quote_only = mode in {"quote-loopback", "quote-official"}
    release_mode = mode in {"release-loopback", "release-official"}
    recovery_mode = mode == "recovery-loopback"
    assert mode == "plain" or quote_only and action == "cancel" or (release_mode or recovery_mode) and action == "start"
    assert recovery_mode == bool(mock_ws["recovery"])
    assert not official or os.environ["PULSE_OFFICIAL_APPROVED"] == "yes"
    assert mode != "release-official" or os.environ["PULSE_LIVE_APPROVED"] == "yes"
    pin = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert dict(zip(("head", "tree", "dist"), pin, strict=True)) == PINS
    evidence = {"verified": False, "mode": f"{mode}-{action}", "supplier_actual_usd": None if release_mode and official else 0,
                "lovart_original": provenance, "brief": BRIEF, **SCENARIO}
    provider, state = local_agent
    trace, native_turns, mcp = [], [], []
    state["respond"] = calls(action, trace)
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_mcp_call_tool", LocalLlmProvider._mcp_call_tool.__get__(provider))
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    app_port = urlsplit(app_url).port
    monkeypatch.setattr(PromptServer.instance, "port", app_port)
    local_request = LocalLlmProvider._request_json.__get__(provider)
    model_request = provider._request_json
    broadcast = bot_turns.broadcast

    async def request(session, verb, url, **kwargs):
        target = urlsplit(url)
        if target.path != "/comfyart/mcp":
            return await model_request(session, verb, url, **kwargs)
        assert target.hostname == "127.0.0.1" and target.port == app_port
        result = await local_request(session, verb, url, **kwargs)
        body = kwargs["json_body"]
        mcp.append({"method": body["method"], "tool": body.get("params", {}).get("name"),
                    "error": result.get("error") or result.get("result", {}).get("isError", False)})
        return result

    def track(event, payload):
        if event == "turn_done":
            native_turns.append(payload)
        return broadcast(event, payload)

    monkeypatch.setattr(provider, "_request_json", request)
    monkeypatch.setattr(bot_turns, "broadcast", track)
    quote_records = []
    quote_steps = provider._quote_steps

    async def collect_quote(*args, **kwargs):
        quote = await quote_steps(*args, **kwargs)
        if quote:
            quote_records.append(quote)
        return quote

    monkeypatch.setattr(provider, "_quote_steps", collect_quote)
    fence = None
    if quote_only:
        if official:
            verify_cancel(os.environ["PULSE_DRY_CANCEL"], SCENARIO, official=False)
        fence, price_attempts, rejected = install_quote_only(
            monkeypatch, out, SCENARIO, official=official, marker=Path(os.environ["PULSE_ATTEMPT"]),
        )
        opening = await balance()
    elif release_mode:
        frozen_quote = verify_cancel(os.environ["PULSE_CANCEL_RECEIPT"], SCENARIO, official=official,
                                     expected_sha256=os.environ.get("PULSE_CANCEL_SHA256"))
        mock_ws["price"][MODEL] = float(frozen_quote["amount_usd"])
        fence = PulseOneStill(monkeypatch, out, SCENARIO, frozen_quote, mock_ws, live=official,
                              marker=Path(os.environ["PULSE_ATTEMPT"]), maximum=Decimal(os.environ["PULSE_MAX_USD"]),
                              proxy=os.environ.get("HTTPS_PROXY"))
        fence.opening = await fence.balance()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: ws_forward.append(ws))
        page = await ctx.new_page()
        supplier_browser_jobs = []
        native_starts, native_jobs, browser_rejected = [], [], []

        async def controlled_browser(route):
            inbound = route.request
            address = urlsplit(inbound.url)
            if address.scheme in {"http", "https"} and address.hostname != "127.0.0.1":
                await route.abort()
                return
            if inbound.method != "POST":
                await route.continue_()
                return
            if address.path.endswith("/answer") and inbound.post_data_json.get("selected") == ["start"]:
                challenge = fence.release if release_mode else None
                if not challenge or native_starts or not address.path.endswith(f"/{challenge['ask_id']}/answer"):
                    browser_rejected.append("unbound_start")
                    await route.abort()
                    return
                native_starts.append(challenge["ask_id"])
            if address.path.endswith("/wavespeed/run"):
                inputs = inbound.post_data_json["inputs"]
                permitted = (release_mode and len(native_starts) == 1 and not native_jobs
                             and fence.confirmation == native_starts[0] and inputs.get("confirmed") is True
                             and inputs.get("feature") == "text_to_image" and inputs.get("model") == MODEL
                             and (inputs.get("width"), inputs.get("height")) == PIXELS
                             and not any(inputs.get(key) for key in ("image", "images", "refs", "base", "mask"))
                             and sha256(inputs.get("prompt", "").encode()).hexdigest() == SCENARIO["prompt_sha256"])
                if not permitted:
                    browser_rejected.append("unbound_static_submit")
                    await route.abort()
                    return
                native_jobs.append("accepted_static")
            await route.continue_()

        if quote_only or release_mode:
            await ctx.route("**/*", controlled_browser)
        page.on("request", lambda req: supplier_browser_jobs.append(req.url)
                if req.method == "POST" and urlsplit(req.url).path.endswith("/wavespeed/run") else None)
        try:
            await page.goto(app_url + "?view=skills")
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for()
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for()
            assert not await page.get_by_test_id("skill-run-dialog").count()
            await _bind_open_project(page)
            async with page.expect_response(lambda x: x.request.method == "POST" and x.url.endswith("/send")) as sent:
                await _send_text(page, BRIEF)
            sent = await sent.value
            assert sent.ok and sent.request.post_data_json["text"] == BRIEF and sent.request.post_data_json["refs"] == []
            question = page.locator('[data-testid="question-dock"] .ca-q')
            await assert_unclicked(question, INTAKE)
            assert trace == ["ask_user"] and not mock_ws["quotes"] and not mock_ws["submits"]
            assert not await current_images(page)
            await question.screenshot(path=str(out / "01-native-intake.png"))
            for _, prompt, options in INTAKE:
                block = question.locator(".ca-q__block").filter(has_text=prompt)
                option = block.locator("button.ca-q__opt").first
                assert options[0] in await option.inner_text()
                await option.click()
            async with page.expect_response(lambda x: x.request.method == "POST" and x.url.endswith("/answer")) as answered:
                await question.locator(".ca-q__submit").click()
            answered = await answered.value
            assert answered.status == 202 and answered.request.post_data_json["answers"] == ANSWERS
            row = await _wait(lambda: next((q for q in quote_blocks(state["chat"]) if q["status"] == "pending"), None), timeout=25)
            assert row, (trace, mcp)
            assert row["price_state"] == "quote" and len(row["lines"]) == 1 and row["lines"][0]["text"].startswith(ROLE)
            price = {"model_id": MODEL, "input": TIER}
            if quote_only:
                [priced] = fence.prices
                assert priced["model"] == MODEL and priced["parameters"] == TIER and price_attempts == ["price"]
                assert mock_ws["quotes"] == ([] if official else [price])
                [native] = quote_records
                [line] = native.lines
                amount = Decimal(priced["amount_usd"])
                assert Decimal(str(native.total)) == Decimal(str(line.amount)) == amount
            else:
                assert mock_ws["quotes"] == [price]
            assert not mock_ws["submits"] and not await current_images(page)
            card = page.get_by_test_id("chat-inline-planquote")
            await card.screenshot(path=str(out / "02-static-quote.png"))
            if release_mode:
                await fence.await_release(row)
            async with page.expect_response(lambda x: x.request.method == "POST"
                                            and x.url.endswith(f"/{row['ask_id']}/answer")) as click:
                button = "ok" if action == "start" else "cancel"
                await card.get_by_test_id(f"chat-inline-confirm-{button}").click()
            click = await click.value
            assert click.status == 202 and click.request.post_data_json["selected"] == [action]
            evidence.update(native_quote=row, choice_http=click.status, supplier_price_input=price)
            if action == "cancel":
                done = await _wait(lambda: native_turns[-1] if native_turns else None, timeout=12)
                assert done["run"]["stop"]["code"] == "user_stop:quote_declined"
                assert trace == ["ask_user", "update_plan", "quote_plan"] and not mock_ws["submits"]
                assert not await current_images(page) and not supplier_browser_jobs
                if quote_only:
                    closing = await balance()
                    delta = opening - closing
                    assert delta == 0 and not fence.blocked and not rejected and not browser_rejected
                    assert all(item["kind"] == "llm_tokens" for item in store.list_usage_events())
                    evidence.update(official_price=official, supplier_mode="official" if official else "dry",
                                    native_starts=0, confirmed_job_posts=0, supplier_uploads=0, supplier_submits=0,
                                    uploaded_refs=0, canvas_images=0, stage_two_quotes=0, source_count=0, browser_jobs=[],
                                    supplier_blocked=fence.blocked, fallback_blocks=rejected, prices=fence.prices,
                                    price_attempts=len(price_attempts), wallet_delta_usd=str(delta),
                                    wallet_opening_usd=str(opening), wallet_closing_usd=str(closing),
                                    quote_total_usd=str(amount),
                                    cancel={"ask_id": row["ask_id"], "http": click.status, "selected": ["cancel"]})
                await page.screenshot(path=str(out / "03-cancelled-blank-canvas.png"),
                                      mask=[page.get_by_test_id("ws-balance")] if official else [])
            else:
                await assert_unclicked(question, MOTION, timeout=180000 if official else 25000)
                [shape] = await current_images(page)
                supplier_pixels = mock_ws["recovery"]["supplier_original"]["pixels"] if recovery_mode else list(PIXELS)
                assert shape["pixels"] == supplier_pixels
                original = await page.request.get(urljoin(app_url, shape["src"]))
                assert original.ok
                raw = await original.body()
                if not official:
                    assert sha256(raw).hexdigest() == mock_ws["sha256"]
                with Image.open(BytesIO(raw)) as image:
                    assert list(image.size) == supplier_pixels
                [submitted] = mock_ws["submits"]
                model, body = submitted
                assert model == MODEL and body["prompt"] == PROMPT and body["aspect_ratio"] == "9:16"
                assert "images" not in body and len(supplier_browser_jobs) == 1
                assert len(quote_blocks(state["chat"])) == 1
                assert len(mock_ws["quotes"]) == (2 if release_mode and not official else 1)
                assert trace == ["ask_user", "update_plan", "quote_plan", "generate_image",
                                 "wait_generation", "update_plan", "ask_user"]
                await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }")
                filename = ("03-static-and-unanswered-motion.png" if official or recovery_mode
                            else "03-simulated-static-and-unanswered-motion.png")
                await page.screenshot(path=str(out / filename), mask=[page.get_by_test_id("ws-balance")] if official else [])
                evidence.update(shape=shape, canvas_original_sha256=sha256(raw).hexdigest(),
                                unanswered_motion_questions=[key for key, _, _ in MOTION])
                if recovery_mode:
                    evidence.update(real_supplier_task=mock_ws["recovery"]["task"],
                                    real_supplier_original=mock_ws["recovery"]["supplier_original"],
                                    supplier_bytes_replayed_on_loopback=True, requested_pixels=list(PIXELS),
                                    literal_requested_pixels_match=supplier_pixels == list(PIXELS))
                if release_mode:
                    assert not browser_rejected and len(native_starts) == len(native_jobs) == 1
                    assert fence.price_count == 2 and fence.task
                    assert fence.original["sha256"] == sha256(raw).hexdigest()
                    wallet_delta = fence.opening - await fence.balance()
                    assert wallet_delta == fence.amount
                    (out / ("canvas-" + fence.original["filename"])).write_bytes(raw)
                    evidence.update(supplier_task=fence.task, supplier_original=fence.original, native_starts=1,
                                    supplier_price_requests=fence.price_count, wallet_delta_usd=str(wallet_delta),
                                    supplier_actual_usd=str(wallet_delta) if official else 0)
            evidence["verified"] = True
        finally:
            if not evidence["verified"]:
                await page.screenshot(path=str(out / "diagnostic.png"), timeout=5000,
                                      mask=[page.get_by_test_id("ws-balance")] if official else [])
            evidence.update(tool_order=trace, mcp=mcp, quote_count=len(mock_ws["quotes"]),
                            static_supplier_submits=len(mock_ws["submits"]), video_supplier_submits=0,
                            native_paid_browser_job_count=len(supplier_browser_jobs), browser_rejected=browser_rejected,
                            turns=native_turns)
            receipt_path = out / "evidence.json"
            receipt_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n")
            if quote_only and evidence["verified"]:
                digest = sha256(receipt_path.read_bytes()).hexdigest()
                verification = verify_cancel(receipt_path, SCENARIO, official=official,
                                             expected_sha256=digest if official else None)
                (out / "verification.json").write_text(json.dumps(verification, indent=2) + "\n")
            _cancel_asks(state.get("chat"))
            await browser.close()
