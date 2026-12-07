"""Supplementary photo-input browser replay through real shared HTTP/MCP."""
import io
import json
import os
import re
import subprocess
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit
from xml.etree.ElementTree import parse as parse_junit

import pytest
from aiohttp import ClientSession, web
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright

import test_e2e_comment_edit as host
from case_fixture import ANSWERS, BRIEF, NAMES, PROMPTS, PROVENANCE, QUESTIONS, RATIOS, RESULT, SIZES, SKILL, scripted
from ComfyArt.api import bot_turns, chat_store, gen_ledger, paid_guard, providers, wavespeed
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from server import PromptServer
from before_transport import ReleasedOneReference, attempt_status, verify_cancelled_quote

SCENARIO_PATH = Path(os.environ["BEFORE_AFTER_SCENARIO"])
SCENARIO = json.loads(SCENARIO_PATH.read_bytes())
UPLOAD_SIZE = tuple(SCENARIO["after_actual_pixels"])
NATIVE_ACTION = os.environ["BEFORE_AFTER_ACTION"]
RELEASE_MODE = os.environ["BEFORE_AFTER_RELEASE_MODE"]
LIVE = RELEASE_MODE == "live"
QUOTE_PATH = Path(os.environ["BEFORE_AFTER_RELEASE_QUOTE"])
QUOTE_SHA256 = os.environ["BEFORE_AFTER_RELEASE_QUOTE_SHA256"]
RECEIPT_OFFICIAL = json.loads(QUOTE_PATH.read_bytes())["official_price"]
OFFICIAL_PRICE = LIVE
CANVAS_SIZES = [UPLOAD_SIZE, *SIZES]

PAID_ENDPOINT = re.compile(r"/(?:bot/(?:chats/[^/]+/)?send|asks/[^/]+/answer|wavespeed/run|mcp_command_result)$")
FIXTURE_PRICES = {
    "bytedance/seedream-v4.5/edit": 0.04,
    "openai/gpt-image-2.6-flare/text-to-image": 0.04,
    "openai/gpt-image-2.6-flare/edit": 0.07,
    "openai/gpt-image-2.6-sunburst/edit": 0.07,
    "google/nano-banana-pro/text-to-image": 0.04,
    "google/nano-banana-pro/edit": 0.07,
}


def colored_fixture(index, size):
    colors = [(45, 96, 93), (105, 71, 52), (72, 81, 120)]
    image = Image.new("RGB", size, colors[index])
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=100)
    title = ("MOCK BEFORE DERIVATION", "MOCK FINAL 16:9", "FIXTURE UPLOAD AFTER")[index]
    draw.text((size[0] // 2, size[1] // 2), title, fill="white", font=font, anchor="mm")
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    base_handle = web.Application._handle
    assets = [colored_fixture(index, size) for index, size in enumerate(SIZES)]
    asset_sha256 = [sha256(data).hexdigest() for data in assets]
    uploads, wire, bound = {}, [], {}
    quote_fee = Decimal(json.loads(QUOTE_PATH.read_bytes())["quote_total_usd"])
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({name: host.FIXTURE[name] for name in FIXTURE_PRICES})
    if overlay := os.environ.get("BEFORE_AFTER_CATALOG_OVERLAY"):
        catalog = json.loads(Path(overlay).read_bytes())
        for model_id, entry in catalog.items():
            assert model_id.startswith("bytedance/seedream-v4.5") and entry["model_id"] == model_id
            models[model_id] = entry
    monkeypatch.setattr(host, "MODELS", list(models.values()))

    async def handle(app, request):
        path, method = request.path, request.method
        if path == "/api/v3/balance" and method == "GET":
            count = len(bound["supplier"]["submits"])
            return web.json_response({"code": 200, "data": {"balance": str(Decimal("10") - quote_fee * count)}})
        if path == "/api/v3/media/upload/binary" and method == "POST":
            async for part in await request.multipart():
                if part.name == "file":
                    data = bytes(await part.read())
                    assert not uploads and sha256(data).hexdigest() == SCENARIO["after_source_sha256"]
                    with Image.open(io.BytesIO(data)) as source:
                        assert source.format == SCENARIO["source_format"] and source.size == UPLOAD_SIZE
                    uri = str(request.url.with_path(f"/cdn/imported-after-{len(uploads) + 1}.jpg").with_query(None))
                    uploads[uri] = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
                    wire.append({"event": "upload", "url": uri, **uploads[uri]})
                    return web.json_response({"code": 200, "data": {"download_url": uri}})
            raise web.HTTPBadRequest(text="expected upload")
        if path.startswith("/api/v3/predictions/") and path.endswith("/result"):
            task = path.split("/")[-2]
            index = int(task.removeprefix("task")) - 1
            assert 0 <= index < len(assets), task
            url = str(request.url.with_path(f"/cdn/fixture-{index}.png").with_query(None))
            wire.append({"event": "result", "task": task, "sha256": asset_sha256[index]})
            return web.json_response({"code": 200, "data": {"id": task, "status": "completed", "outputs": [url]}})
        if path.startswith("/cdn/fixture-"):
            index = int(Path(path).stem.removeprefix("fixture-"))
            return web.Response(body=assets[index], content_type="image/png")
        if method == "POST" and path.startswith("/api/v3/"):
            body = await request.json()
            pricing = path.endswith("/model/price")
            if pricing:
                assert body == {"model_id": SCENARIO["model"], "input": SCENARIO["tier"]}
            else:
                assert path == "/api/v3/" + SCENARIO["model"] and len(uploads) == 1
                expected = {**SCENARIO["provider_payload"], "images": list(uploads), "prompt": PROMPTS[0]}
                assert body == expected, body
            wire.append({"event": "quote" if pricing else "submit", "path": path, "body": body})
        return await base_handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", handle)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"].update({**FIXTURE_PRICES, SCENARIO["model"]: float(quote_fee)})
        bound["supplier"] = state
        state.update(uploads=uploads, wire=wire, fixture_sha256=asset_sha256)
        yield state


def quote_blocks(chat_id):
    return [block for msg in chat_store.list_messages(chat_id) for block in msg.get("blocks", [])
            if block.get("kind") == "plan_quote"]


async def snapshot(page):
    return await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
      const a = window.__caEditor.getAsset(s.props.assetId);
      return {shape:s.id, asset:a?.id, pixels:[a?.props.w,a?.props.h], src:a?.props.src};
    })""")


async def active_quote(page, chat_id, earlier):
    def pending():
        return next((q for q in quote_blocks(chat_id) if q["status"] == "pending" and q["ask_id"] not in earlier), None)
    row = await _wait(pending, timeout=20)
    assert row is not None, "no new pending quote in the shared flow"
    card = page.get_by_test_id("chat-inline-planquote")
    await card.wait_for(timeout=8000)
    assert await card.count() == 1
    return row, card


async def render_canvas(page, shapes):
    await page.evaluate("() => { const e=window.__caEditor; e.selectNone(); e.zoomToFit({animation:{duration:0}}); }")
    await page.wait_for_function("""ids => ids.every(id => {
      const image=document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`);
      return image?.complete && image.naturalWidth>0 && image.getBoundingClientRect().width>40;
    })""", arg=[item["shape"] for item in shapes], timeout=12000)
    return await page.evaluate("""async ids => {
      const imgs=ids.map(id=>document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`));
      await Promise.all(imgs.map(img=>img.decode()));
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      return imgs.map(img=>({src:img.currentSrc,pixels:[img.naturalWidth,img.naturalHeight],bounds:img.getBoundingClientRect().toJSON()}));
    }""", [item["shape"] for item in shapes])


async def test_before_after_supplied_photo(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ["BEFORE_AFTER_ARTIFACTS"])
    provider, state = local_agent
    state["respond"] = scripted(state, SCENARIO.get("generation_options"), NATIVE_ACTION)
    source_path = Path(os.environ["BEFORE_AFTER_SOURCE"])
    upload = source_path.read_bytes()
    upload_sha = sha256(upload).hexdigest()
    assert upload_sha == SCENARIO["after_source_sha256"]
    assert sha256(PROMPTS[0].encode()).hexdigest() == "6a8b7db3bbd754a94640a11df13e6499d3c1fe48f5fc20be4580cc9e1c07e337"
    with Image.open(io.BytesIO(upload)) as source:
        assert source.size == UPLOAD_SIZE and source.format == SCENARIO["source_format"]
        source.verify()
    filename = SCENARIO["source_path"]
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    origin = urlsplit(app_url)
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)
    real_request = LocalLlmProvider._request_json.__get__(provider)
    fake_model_request = provider._request_json
    base_mcp = LocalLlmProvider._mcp_call_tool.__get__(provider)
    rpc_wire = []

    async def loopback_mcp_request(session, method, url, **kwargs):
        target = urlsplit(url)
        if target.path != "/comfyart/mcp":
            return await fake_model_request(session, method, url, **kwargs)
        assert target.hostname == "127.0.0.1" and target.port == origin.port
        result = await real_request(session, method, url, **kwargs)
        request = kwargs["json_body"]
        rpc_wire.append({
            "method": request["method"], "tool": request.get("params", {}).get("name"),
            "is_error": (result.get("result") or {}).get("isError"),
            "rpc_error": result.get("error"),
        })
        return result

    monkeypatch.setattr(provider, "_request_json", loopback_mcp_request)
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    evidence = {"baseline": PROVENANCE, "external_cost_usd": 0, "fixture": "scripted LLM, real imported After JPEG, synthetic Before output"}
    evidence["pins"] = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert dict(zip(("head", "tree", "dist"), evidence["pins"], strict=True)) == SCENARIO["pins"]
    evidence.update(stage=2, role=SCENARIO["role"], source_provenance=SCENARIO["source_provenance"], native_action=NATIVE_ACTION,
                    stage_one_receipt_sha256=SCENARIO["stage_one_receipt_sha256"],
                    supplier_output_is_synthetic=True, before_requested_pixels=SCENARIO["before_requested_pixels"])
    evidence["requested_user_count"] = paid_guard.requested_count(BRIEF)
    traffic, tool_trace, clicks, finished = [], [], [], []
    browser_jobs, browser_rejected, browser_external, native_starts, quote_values = [], [], [], [], []
    original_broadcast = bot_turns.broadcast
    assert RELEASE_MODE in ("simulate", "live") and NATIVE_ACTION == "start"
    assert sha256(BRIEF.encode()).hexdigest() == SCENARIO["brief_sha256"]
    assert sha256(PROMPTS[0].encode()).hexdigest() == SCENARIO["prompt_sha256"]
    assert SCENARIO["intake_answers"] == ANSWERS
    scenario_sha = sha256(SCENARIO_PATH.read_bytes()).hexdigest()
    assert sha256(QUOTE_PATH.read_bytes()).hexdigest() == QUOTE_SHA256
    assert json.loads(QUOTE_PATH.read_bytes())["scenario_sha256"] == scenario_sha
    assert not LIVE or (RECEIPT_OFFICIAL and os.environ.get("BEFORE_AFTER_LIVE_APPROVED") == "yes")
    quote = verify_cancelled_quote(QUOTE_PATH, SCENARIO, live=RECEIPT_OFFICIAL, expected_sha256=QUOTE_SHA256)
    if LIVE:
        rehearsal_path = Path(os.environ["BEFORE_AFTER_RELEASE_REHEARSAL"])
        rehearsal = json.loads(rehearsal_path.read_bytes())
        [suite] = parse_junit(rehearsal_path.with_name("browser.xml")).getroot().findall("testsuite")
        assert suite.get("tests") == "1" and all(suite.get(key) == "0" for key in ("failures", "errors", "skipped"))
        assert rehearsal["verified"] and rehearsal["mode"] == "simulate-release"
        assert rehearsal["scenario_sha256"] == scenario_sha and rehearsal["official_quote_sha256"] == QUOTE_SHA256
        assert rehearsal["pins"] == SCENARIO["pins"] and rehearsal["after_source_sha256"] == upload_sha
        assert rehearsal["model"] == SCENARIO["model"] and rehearsal["tier"] == SCENARIO["tier"]
        assert rehearsal["final_quotes"] == 0 and not rehearsal["browser_rejected"]
        assert rehearsal["native_starts"] == rehearsal["supplier_uploads"] == rehearsal["supplier_submits"] == 1
        assert rehearsal["supplier_price_requests"] == 2 and rehearsal["physical_dimensions_match"]
        assert rehearsal["billing_is_local_simulation"] and rehearsal["actual_external_cost_usd"] == 0
        assert rehearsal["duplicate_reservation_blocked"]
        assert rehearsal["wallet_delta_usd"] == rehearsal["usage_usd"] == quote["amount_usd"]
    marker = Path(os.environ["BEFORE_AFTER_RELEASE_MARKER"])
    # An authenticated Cancel can be replayed against a fake supplier for end-to-end rehearsal.
    # Keep the receipt identity while choosing the current transport independently.
    fence = ReleasedOneReference(monkeypatch, out, SCENARIO, {**quote, "live": LIVE}, mock_ws,
                                 live=LIVE, marker=marker, maximum=Decimal(os.environ["BEFORE_AFTER_MAX_USD"]),
                                 proxy=os.environ.get("HTTPS_PROXY"))
    fence.opening = await fence.balance()
    previous_quote = provider._quote_steps

    async def record_quote(*args, **kwargs):
        quoted = await previous_quote(*args, **kwargs)
        if quoted is not None:
            quote_values.append(quoted)
        return quoted

    monkeypatch.setattr(provider, "_quote_steps", record_quote)
    evidence.update(pins=SCENARIO["pins"], mode="live-once" if LIVE else "simulate-release",
                    fixture="scripted LLM; paid reference JPEG; actual Before" if LIVE else
                            "scripted LLM; paid reference JPEG; synthetic Before",
                    supplier_output_is_synthetic=not LIVE, scenario_sha256=scenario_sha,
                    model=SCENARIO["model"], tier=SCENARIO["tier"], brief_sha256=SCENARIO["brief_sha256"],
                    prompt_sha256=SCENARIO["prompt_sha256"], intake_answers=ANSWERS, after_source_sha256=upload_sha,
                    source_count=1, official_quote_sha256=QUOTE_SHA256, price_receipt_is_official=RECEIPT_OFFICIAL,
                    actual_external_cost_usd=None if LIVE else 0, billing_is_local_simulation=not LIVE,
                    local_catalog_overlay_sha256=sha256(Path(overlay).read_bytes()).hexdigest()
                    if (overlay := os.environ.get("BEFORE_AFTER_CATALOG_OVERLAY")) else None)

    def track_event(event, payload):
        if event == "turn_done":
            finished.append(dict(payload))
        return original_broadcast(event, payload)

    monkeypatch.setattr(bot_turns, "broadcast", track_event)

    async def mcp_tool(session, endpoint, name, args):
        guard = paid_guard.TURNS.get(state["chat"])
        before = dict(cap=guard.cap, user_count=guard.user_count, used=dict(guard.used)) if guard else None
        text, images = await base_mcp(session, endpoint, name, args)
        tool_trace.append({"name": name, "args": args, "result": text, "guard_before": before,
                           "posts_after": len(mock_ws["submits"])})
        return text, images

    monkeypatch.setattr(provider, "_mcp_call_tool", mcp_tool)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                            service_workers="block")
        async def browser_boundary(route):
            request = route.request
            target = urlsplit(request.url)
            if target.scheme in {"http", "https"} and target.hostname != "127.0.0.1":
                browser_external.append("blocked")
                await route.abort()
                return
            if request.method == "POST" and target.path.endswith("/answer"):
                if request.post_data_json.get("selected") == ["start"]:
                    expected = fence.release and f"/{fence.release['ask_id']}/answer"
                    if native_starts or not expected or not target.path.endswith(expected):
                        browser_rejected.append("unbound_start")
                        await route.abort()
                        return
                    native_starts.append("accepted_start_request")
            if request.method == "POST" and target.path.endswith("/wavespeed/run"):
                inputs = request.post_data_json["inputs"]
                source = state["upload"]["src"]
                fields = parse_qs(urlsplit(source).query)
                folder, filename = fields["subfolder"][0], fields["filename"][0]
                tagged_source = f"{folder}/{filename} [input]" if folder else f"{filename} [input]"
                permitted = (
                    len(native_starts) == 1 and fence.confirmation == fence.release["ask_id"]
                    and not browser_jobs and inputs.get("confirmed") is True
                    and inputs.get("feature") == "image_edit" and inputs.get("model") == SCENARIO["model"]
                    and tuple(inputs.get(field) for field in ("width", "height")) == tuple(SCENARIO["before_requested_pixels"])
                    and inputs.get("images") == [tagged_source] and inputs.get("size_lock") is True
                    and not any(inputs.get(key) for key in ("image", "refs", "base", "mask", "controls"))
                    and sha256(inputs.get("prompt", "").encode()).hexdigest() == SCENARIO["prompt_sha256"]
                )
                if not permitted:
                    browser_rejected.append("unbound_native_generation")
                    await route.abort()
                    return
                browser_jobs.append("accepted_generation_request")
            await route.continue_()

        await context.route("**/*", browser_boundary)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def audit(response):
            path = urlsplit(response.url).path
            if response.request.method == "POST" and PAID_ENDPOINT.search(path):
                traffic.append({"path": path, "status": response.status, "body": response.request.post_data_json})

        page.on("response", audit)
        try:
            await page.goto(app_url + "?view=skills")
            wall = page.get_by_test_id("skills-wall")
            await wall.wait_for(timeout=12000)
            tile = wall.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=10000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
            assert not await page.locator('[data-testid="skill-run-dialog"]').count()
            await _bind_open_project(page)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(
                {"name": filename, "mimeType": SCENARIO["source_mime"], "buffer": upload}
            )
            await page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip").wait_for(timeout=14000)
            [anchor] = await snapshot(page)
            assert tuple(anchor["pixels"]) == UPLOAD_SIZE
            state["upload"] = anchor
            evidence["input"] = {**anchor, "sha256": upload_sha, "filename": filename, "role": "After / right"}
            await render_canvas(page, [anchor])
            source = await page.request.get(urljoin(app_url, anchor["src"]))
            assert source.ok and await source.body() == upload
            evidence["input"]["canvas_sha256"] = sha256(await source.body()).hexdigest()
            evidence["input"]["chooser_and_canvas_bytes_equal"] = True
            await page.screenshot(path=str(out / "00-imported-real-after.png"),
                                  mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")

            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as posted:
                await _send_text(page, BRIEF)
            sent = await posted.value
            evidence["exact_send"] = sent.request.post_data_json
            assert sent.status == 200 and evidence["exact_send"]["text"] == BRIEF
            [sent_ref] = evidence["exact_send"]["refs"]
            assert sent_ref["id"] == anchor["shape"] and sent_ref["src"] == anchor["src"]
            assert sent_ref["name"] == filename and evidence["exact_send"].get("skill")
            assert not evidence["exact_send"].get("preset")
            question = page.locator('[data-testid="question-dock"] .ca-q')
            await question.wait_for(timeout=24000)
            assert await question.count() == 1
            for index, spec in enumerate(QUESTIONS, 1):
                block = question.locator(".ca-q__block").filter(has_text=spec["prompt"])
                if not await block.count():
                    await question.locator(".ca-q__submit").click()
                await block.wait_for(timeout=6000)
                await block.evaluate("(node) => node.scrollIntoView({block:'nearest',behavior:'instant'})")
                assert not await block.locator(".ca-q__opt[data-on], .ca-q__rec").count()
                expected = [choice["label"] for choice in spec["options"]]
                assert len(await block.locator("button.ca-q__opt").all()) == len(expected)
                await question.screenshot(path=str(out / f"01-question-{index}-{spec['id']}.png"))
                [letter] = ANSWERS[spec["id"]]["selected"]
                choice_index = ord(letter) - ord("A")
                option = block.locator("button.ca-q__opt").nth(choice_index)
                assert expected[choice_index] in await option.inner_text()
                await option.click()
                assert await block.locator(".ca-q__opt[data-on] .ca-q__letter").all_inner_texts() == [letter]
                assert not mock_ws["quotes"] and not mock_ws["submits"]
                assert not await page.get_by_test_id("chat-inline-planquote").count()
            await question.screenshot(path=str(out / "01-question-selected.png"))
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as posted:
                await question.locator(".ca-q__submit").click()
            answered = await posted.value
            assert answered.status == 202 and answered.request.post_data_json["answers"] == ANSWERS
            evidence["answers"] = answered.request.post_data_json

            seen = set()
            for index, title in enumerate(NAMES):
                row, card = await active_quote(page, state["chat"], seen)
                seen.add(row["ask_id"])
                assert len(row["lines"]) == 1 and title in await card.inner_text()
                placed = await snapshot(page)
                assert placed == [anchor] and not mock_ws["uploads"]
                source = await page.request.get(urljoin(app_url, anchor["src"]))
                assert source.ok and sha256(await source.body()).hexdigest() == upload_sha
                wire_quote = {"model_id": SCENARIO["model"], "input": SCENARIO["tier"]}
                assert mock_ws["quotes"] == [wire_quote] and fence.price_count == 1
                [quote_value] = quote_values
                [line] = quote_value.lines
                assert line.units == 1 and line.source == "quote" and not line.unpriced
                assert fence.amount == Decimal(str(quote_value.total)) == Decimal(str(line.amount))
                evidence.update(expected_model=SCENARIO["model"], expected_price_input=SCENARIO["tier"],
                                quote_total_usd=str(fence.amount), native_quote=row)
                assert anchor["asset"] and not mock_ws["submits"]
                assert [item["shape"] for item in placed] == [item["shape_id"] for item in state["placed"]]
                assert [tuple(item["pixels"]) for item in placed] == CANVAS_SIZES[:index + 1]
                assert len(placed) == index + 1 and len(mock_ws["submits"]) == index
                await card.screenshot(path=str(out / f"02-quote-{index + 1}.png"))
                clicks.append({"card": row, "prior_submits": index, "prior_canvas": placed, "start": None})
                await fence.await_release(row)
                async with page.expect_response(
                    lambda r: r.request.method == "POST" and r.url.endswith(f"/{row['ask_id']}/answer")
                ) as posted:
                    control = "ok" if NATIVE_ACTION == "start" else "cancel"
                    await card.get_by_test_id(f"chat-inline-confirm-{control}").click()
                responded = await posted.value
                assert responded.status == 202 and responded.request.post_data_json["selected"] == [NATIVE_ACTION]
                clicks[-1][NATIVE_ACTION] = responded.request.post_data_json
            await page.get_by_text(RESULT, exact=True).wait_for(timeout=300000 if LIVE else 30000)
            await page.wait_for_function("() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').length===2")
            shapes = await snapshot(page)
            assert [item["shape"] for item in shapes] == [receipt["shape_id"] for receipt in state["placed"]]
            delivered_pixels = tuple(fence.original["pixels"])
            canvas_sizes = [UPLOAD_SIZE, delivered_pixels]
            assert [tuple(item["pixels"]) for item in shapes] == canvas_sizes and len({item["src"] for item in shapes}) == 2
            assert LIVE or delivered_pixels == SIZES[0]
            decoded = await render_canvas(page, shapes)
            originals = []
            for index, (item, size) in enumerate(zip(shapes, canvas_sizes, strict=True)):
                response = await page.request.get(urljoin(app_url, item["src"]))
                assert response.ok, await response.text()
                data = await response.body()
                with Image.open(io.BytesIO(data)) as image:
                    assert image.size == size
                    detected_format = image.format
                media_sha256 = sha256(data).hexdigest()
                content_type = response.headers["content-type"].split(";", 1)[0]
                originals.append({"src": item["src"], "pixels": size, "sha256": media_sha256,
                                  "bytes": len(data), "format": detected_format, "content_type": content_type})
                if index == 1:
                    assert media_sha256 == fence.original["sha256"] and len(data) == fence.original["bytes"]
                    assert detected_format == fence.original["format"] and content_type == fence.original["content_type"]
                    if LIVE:
                        extension = fence.original["filename"].rsplit(".", 1)[-1]
                        with (out / f"canvas-original.{extension}").open("xb") as output:
                            output.write(data)
            all_orig_sha = [upload_sha, fence.original["sha256"]]
            assert LIVE or all_orig_sha[1:] == mock_ws["fixture_sha256"]
            assert [item["sha256"] for item in originals] == all_orig_sha
            assert len(mock_ws["uploads"]) == 1
            supplier_shas = list(mock_ws["uploads"].values()) if LIVE else [row["sha256"] for row in mock_ws["uploads"].values()]
            assert supplier_shas == [upload_sha]
            evidence.update(canvas=shapes, decoded_canvas=decoded, downloaded_originals=originals)
            await page.screenshot(path=str(out / "03-before-and-imported-after.png"),
                                  mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")
            assert len(mock_ws["submits"]) == len(quote_blocks(state["chat"])) == 1
            assert not await question.count() and not await page.get_by_test_id("chat-inline-planquote").count()
            posts = [body for _model, body in mock_ws["submits"]]
            assert [{key: body.get(key) for key in SCENARIO["provider_payload"]} for body in posts] == [SCENARIO["provider_payload"]]
            assert [len(body.get("images") or []) for body in posts] == [1]
            if not LIVE:
                for index, body in enumerate(posts):
                    uploaded = [mock_ws["uploads"][url]["sha256"] for url in body.get("images", [])]
                    assert uploaded == all_orig_sha[:index + 1]
            actual_gen = [item["args"] for item in tool_trace if item["name"] == "generate_image"]
            assert [args.get("refs") or [] for args in actual_gen] == [
                [receipt["shape_id"] for receipt in state["placed"][:index + 1]] for index in range(1)]
            assert [args.get("ref_modes") or [] for args in actual_gen] == [["content"]]
            assert sum(row["path"].endswith("/wavespeed/run") for row in traffic) == 1
            actual_wait = [item for item in tool_trace if item["name"] == "wait_generation"]
            assert all(step["guard_before"]["cap"] == step["guard_before"]["user_count"] == 1 for step in actual_wait)
            assert actual_wait[-1]["guard_before"]["used"] == dict.fromkeys(NAMES, 1)
            plan_updates = [item["args"]["steps"] for item in tool_trace if item["name"] == "update_plan"]
            assert [[step["text"] for step in stages if step["status"] == "active"] for stages in plan_updates] == [
                *([name] for name in NAMES), [],
            ]
            assert all(step["status"] == "done" for step in plan_updates[-1])
            terminal = await _wait(lambda: finished[-1] if finished else None, timeout=8)
            assert terminal and terminal["status"] == "done", terminal
            assert fence.price_count == 2 and not browser_rejected
            assert fence.confirmation == row["ask_id"] and len(browser_jobs) == len(native_starts) == 1
            status = attempt_status(marker)
            assert all(status[key] for key in ("upload_attempt", "upload_accepted", "generation_attempt", "generation_accepted"))
            assert status["task"] == fence.task and status["after_source_sha256"] == upload_sha
            with pytest.raises(FileExistsError):
                fence.reserve()
            assert attempt_status(marker) == status and len(mock_ws["submits"]) == 1
            paid_usage = [usage for usage in store.list_usage_events(run_id=f"ws:{fence.task}") if usage["kind"] == "paid_call"]
            [usage] = paid_usage
            ledger = gen_ledger.run(fence.task)
            assert ledger["status"] == "completed" and Decimal(str(ledger["quoted_usd"])) == fence.amount
            assert usage["status"] == "done" and Decimal(str(usage["amount_usd"])) == fence.amount
            delta = fence.opening - await fence.balance()
            assert delta == fence.amount
            evidence.update(verified=True, final_quotes=0, stage_two_quotes=0, native_stage_two_starts=1,
                            source_original_sha256=upload_sha, normalized_source_count=1, supplier_uploads=1,
                            supplier_submits=1, native_starts=1, supplier_price_requests=fence.price_count,
                            physical_dimensions_match=delivered_pixels == SIZES[0], delivered_pixels=delivered_pixels,
                            supplier_fixture=fence.original, canvas_sha256=all_orig_sha[1],
                            task=fence.task, wallet_delta_usd=str(delta), usage_usd=str(usage["amount_usd"]),
                            actual_external_cost_usd=str(delta) if LIVE else 0, duplicate_reservation_blocked=True,
                            visual_disposition=("review_real_before_against_after" if delivered_pixels == SIZES[0]
                                                else "hold_physical_size_mismatch") if LIVE else "synthetic_for_protocol_only")
        finally:
            if not evidence.get("verified"):
                await page.screenshot(path=str(out / "diagnostic.png"), timeout=5000,
                                      mask=[page.get_by_test_id("ws-balance")], mask_color="#ffffff")
            evidence.update(browser_http=traffic, mcp=tool_trace, asks=clicks, provider=mock_ws, turn_done=finished,
                            transport=fence.audit, browser_jobs=browser_jobs, browser_rejected=browser_rejected,
                            non_loopback_browser_requests_blocked=len(browser_external), release_status=attempt_status(marker),
                            model_fixture=state.get("fixture_trace"), placed=state.get("placed"),
                            raw_usage=store.list_usage_events(), mcp_http=rpc_wire)
            (out / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n")
            _cancel_asks(state.get("chat") or "")
            await browser.close()
