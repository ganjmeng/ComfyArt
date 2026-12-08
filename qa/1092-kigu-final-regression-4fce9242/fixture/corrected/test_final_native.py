"""Credential-free Final replay using the two accepted original JPEGs."""
import io
import json
import os
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest
from aiohttp import web
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright

import test_e2e_comment_edit as host
from case_fixture import BRIEF, LABELS, NAMES, PROMPTS, RESULT, SKILL, TRANSPORT_BRIEF, scripted
from ComfyArt.api import bot_turns, chat_store, providers
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from server import PromptServer

SPEC = json.loads(Path(__file__).with_name("scenario.json").read_text())
REFS = SPEC["references"]
OUT_PIXELS = tuple(SPEC["final_pixels"])
ACTION = os.environ["KIGU_FINAL_ACTION"]
VARIANT = os.environ["KIGU_FINAL_VARIANT"]
REQUESTED = BRIEF if VARIANT == "frozen" else TRANSPORT_BRIEF
MODEL = SPEC["model"]
TIER = SPEC["tier"]
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


def digest(data):
    return sha256(data).hexdigest()


def synthetic_final():
    width, height = OUT_PIXELS
    image = Image.new("RGB", OUT_PIXELS, "#725842")
    draw = ImageDraw.Draw(image)
    draw.rectangle((width // 2, 0, width, height), fill="#e7ceb0")
    title = ImageFont.truetype(FONT, 58)
    copy = ImageFont.truetype(FONT, 30)
    for x, label, color in ((width / 4, LABELS[0], "white"), (width * 3 / 4, LABELS[1], "#24201b")):
        draw.text((x, height - 128), label, font=title, fill=color, anchor="mm")
    draw.rectangle((0, 0, width, 115), fill="#272521")
    draw.text((width // 2, 32), "LOCAL SYNTHETIC FINAL FIXTURE", fill="white", anchor="mm", font=copy)
    draw.text((width // 2, 82), LABELS[2], fill="white", anchor="mm", font=copy)
    draw.text((width * 3 / 4, height - 55), LABELS[3], fill="#24201b", anchor="mm", font=copy)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def read_sources():
    sources = []
    for spec, key in zip(REFS, ("KIGU_FINAL_AFTER", "KIGU_FINAL_BEFORE"), strict=True):
        file = Path(os.environ[key])
        data = file.read_bytes()
        assert digest(data) == spec["sha256"]
        with Image.open(io.BytesIO(data)) as image:
            assert image.format == "JPEG" and list(image.size) == spec["pixels"]
            image.verify()
        receipt_raw = file.with_name("evidence.json").read_bytes()
        assert digest(receipt_raw) == spec["receipt_sha256"]
        receipt = json.loads(receipt_raw)
        assert receipt["verified"] and receipt["canvas_sha256"] == spec["sha256"]
        assert receipt["delivered_pixels"] == spec["pixels"]
        sources.append(data)
    return sources


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    original_handle = web.Application._handle
    asset = synthetic_final()
    sources = read_sources()
    expected = {ref["sha256"]: (index, data) for index, (ref, data) in enumerate(zip(REFS, sources, strict=True))}
    uploads, wire = {}, []
    models = {row["model_id"]: row for row in host.MODELS}
    models[MODEL] = host.FIXTURE[MODEL]
    overlay_file = os.environ.get("KIGU_FINAL_CATALOG_SNAPSHOT")
    if overlay_file:
        catalog = json.loads(Path(overlay_file).read_bytes())
        models[MODEL] = catalog[MODEL]
    monkeypatch.setattr(host, "MODELS", list(models.values()))

    async def handle(app, request):
        path, method = request.path, request.method
        if path == "/api/v3/balance" and method == "GET":
            return web.json_response({"code": 200, "data": {"balance": 10.0}})
        if path == "/api/v3/media/upload/binary" and method == "POST":
            assert ACTION == "start"
            pieces = [field async for field in _file_parts(request)]
            [data] = pieces
            checksum = digest(data)
            index, original = expected[checksum]
            assert data == original and checksum not in {value["sha256"] for value in uploads.values()}
            uri = str(request.url.with_path(f"/cdn/final-input-{index + 1}.jpg").with_query(None))
            uploads[uri] = {"sha256": checksum, "bytes": len(data), "slot": index + 1}
            wire.append({"event": "upload", "slot": index + 1, "sha256": checksum})
            return web.json_response({"code": 200, "data": {"download_url": uri}})
        if path == "/api/v3/predictions/task1/result" and method == "GET":
            assert ACTION == "start"
            url = str(request.url.with_path("/cdn/local-final.png").with_query(None))
            wire.append({"event": "result", "sha256": digest(asset)})
            return web.json_response({"code": 200, "data": {"id": "task1", "status": "completed", "outputs": [url]}})
        if path == "/cdn/local-final.png" and method == "GET":
            assert ACTION == "start"
            return web.Response(body=asset, content_type="image/png")
        if method == "POST" and path.startswith("/api/v3/"):
            body = await request.json()
            pricing = path == "/api/v3/model/price"
            if pricing:
                assert not wire and body == {"model_id": MODEL, "input": TIER}
            else:
                assert ACTION == "start" and path == "/api/v3/" + MODEL and len(uploads) == 2
                by_slot = sorted(uploads, key=lambda url: uploads[url]["slot"])
                assert body == {**SPEC["provider_payload"], "images": by_slot, "prompt": PROMPTS[0]}, body
            wire.append({"event": "quote" if pricing else "submit", "path": path, "body": body})
        return await original_handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", handle)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"][MODEL] = 0.04
        state.update(uploads=uploads, wire=wire, fixture_sha256=digest(asset))
        yield state


async def _file_parts(request):
    async for part in await request.multipart():
        assert part.name == "file"
        yield bytes(await part.read())


def quote_blocks(chat_id):
    return [block for msg in chat_store.list_messages(chat_id) for block in msg.get("blocks", [])
            if block.get("kind") == "plan_quote"]


async def snapshot(page):
    return await page.evaluate("""() => {
      const editor = window.__caEditor;
      return editor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
        const asset = editor.getAsset(s.props.assetId);
        const bounds = editor.getShapePageBounds(s.id);
        return {shape:s.id, asset:asset?.id, pixels:[asset?.props.w,asset?.props.h], src:asset?.props.src,
                bounds:[bounds.x,bounds.y,bounds.w,bounds.h]};
      });
    }""")


async def originals_from_canvas(page, app_url, shapes):
    result = []
    for item in shapes:
        response = await page.request.get(urljoin(app_url, item["src"]))
        assert response.ok
        data = await response.body()
        with Image.open(io.BytesIO(data)) as image:
            assert list(image.size) == item["pixels"]
            result.append({**item, "format": image.format, "sha256": digest(data)})
    return result


async def test_final_native_inputs_and_quote(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    assert os.environ.get("GATE") == "1" and not ({"SONA_AUTH_FILE", "HTTPS_PROXY"} & os.environ.keys())
    assert os.environ.get("WAVESPEED_API_KEY") == "mock-not-a-real-key"
    assert urlsplit(os.environ["WAVESPEED_BASE_URL"]).hostname == "127.0.0.1"
    assert digest(BRIEF.encode()) == SPEC["brief_sha256"]
    assert digest(PROMPTS[0].encode()) == SPEC["prompt_sha256"]
    assert list(LABELS) == SPEC["four_labels"] and all(label in PROMPTS[0] for label in LABELS)
    checked = subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True,
    ).splitlines()
    assert dict(zip(("head", "tree", "dist"), checked, strict=True)) == SPEC["pins"]
    out = Path(os.environ["KIGU_FINAL_OUT"])
    sources = read_sources()
    provider, state = local_agent
    dispatched_tools = []
    base_mcp = provider._mcp_call_tool

    async def trace_mcp(session, endpoint, name, arguments):
        dispatched_tools.append(name)
        return await base_mcp(session, endpoint, name, arguments)

    monkeypatch.setattr(provider, "_mcp_call_tool", trace_mcp)
    state["respond"] = scripted(state, SPEC["generation_options"], ACTION)
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    origin = urlsplit(app_url)
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)
    real_request = LocalLlmProvider._request_json.__get__(provider)
    fake_model_request = provider._request_json
    rpc = []

    async def loopback_mcp(session, method, url, **kwargs):
        target = urlsplit(url)
        if target.path != "/comfyart/mcp":
            return await fake_model_request(session, method, url, **kwargs)
        assert target.hostname == "127.0.0.1" and target.port == origin.port
        result = await real_request(session, method, url, **kwargs)
        request = kwargs["json_body"]
        rpc.append({"method": request["method"], "tool": request.get("params", {}).get("name"),
                    "is_error": (result.get("result") or {}).get("isError")})
        return result

    monkeypatch.setattr(provider, "_request_json", loopback_mcp)
    terminal_rows = []
    broadcast = bot_turns.broadcast

    def capture_terminal(event, payload):
        if event == "turn_done":
            terminal_rows.append(dict(payload))
        return broadcast(event, payload)

    monkeypatch.setattr(bot_turns, "broadcast", capture_terminal)
    evidence = {
        "verified": False, "stage": 3, "action": ACTION, "variant": VARIANT, "pins": SPEC["pins"], "synthetic_final": True,
        "external_requests": 0, "actual_external_cost_usd": "0", "references": REFS,
        "request_sha256": digest(REQUESTED.encode()),
        "final_pixels": SPEC["final_pixels"], "labels_pinned_in_prompt": list(LABELS),
        "layout_pinned_in_prompt": {"left": "Before", "right": "After"},
        "scenario_sha256": digest(Path(__file__).with_name("scenario.json").read_bytes()),
    }
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        browser_runs = []
        page.on("response", lambda response: browser_runs.append(response.status)
                if response.request.method == "POST" and urlsplit(response.url).path.endswith("/wavespeed/run") else None)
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
            await _bind_open_project(page)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files([
                {"name": ref["name"], "mimeType": "image/jpeg", "buffer": content}
                for ref, content in zip(REFS, sources, strict=True)
            ])
            ref_chips = page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip")
            await ref_chips.nth(1).wait_for(timeout=14000)
            assert await ref_chips.count() == 2
            inputs = await snapshot(page)
            assert len(inputs) == 2 and len({item["asset"] for item in inputs}) == 2
            imported = await originals_from_canvas(page, app_url, inputs)
            assert [item["sha256"] for item in imported] == [item["sha256"] for item in REFS]
            assert [item["format"] for item in imported] == ["JPEG", "JPEG"]
            first, second = imported
            x, y, width, height = first["bounds"]
            x2, y2, width2, height2 = second["bounds"]
            assert x + width < x2 and y < y2 + height2 and y2 < y + height
            await page.evaluate("""() => { window.__caEditor.zoomToFit({animation:{duration:0}}) }""")
            hits = await page.evaluate("""(items) => {
              const editor = window.__caEditor;
              return items.map(({bounds: [x, y, w, h]}) =>
                  editor.getShapeAtPoint({x: x + w / 2, y: y + h / 2}, {hitInside: true})?.id);
            }""", imported)
            assert hits == [first["shape"], second["shape"]]
            evidence["reference_batch_geometry"] = {
                "ordered_bounds": [first["bounds"], second["bounds"]],
                "matching_center_hit_targets": True,
                "horizontal_gap": x2 - x - width,
            }
            state["inputs"] = inputs
            evidence["inputs"] = imported
            await page.screenshot(path=str(out / "01-both-real-jpeg-sources.png"))

            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as posted:
                await _send_text(page, REQUESTED)
            sent = await posted.value
            request = sent.request.post_data_json
            evidence["send"] = request
            assert sent.status == 200 and request["text"] == REQUESTED
            assert [ref["id"] for ref in request["refs"]] == [item["shape"] for item in inputs]
            assert [ref["src"] for ref in request["refs"]] == [item["src"] for item in inputs]
            assert [ref["name"] for ref in request["refs"]] == [ref["name"] for ref in REFS]
            assert request.get("skill") and not request.get("preset")

            row = await _wait(lambda: next((q for q in quote_blocks(state["chat"]) if q["status"] == "pending"), None), timeout=22)
            assert row is not None, terminal_rows
            card = page.get_by_test_id("chat-inline-planquote")
            await card.wait_for(timeout=8000)
            assert await card.count() == 1 and len(row["lines"]) == 1 and NAMES[0] in await card.inner_text()
            assert mock_ws["quotes"] == [{"model_id": MODEL, "input": TIER}]
            assert not mock_ws["submits"] and not mock_ws["uploads"] and not browser_runs
            assert not await page.locator('[data-testid="question-dock"] .ca-q').count()
            assert await originals_from_canvas(page, app_url, inputs) == imported
            evidence["native_quote"] = row
            await card.screenshot(path=str(out / "02-native-two-reference-final-quote.png"))
            async with page.expect_response(
                lambda r: r.request.method == "POST" and r.url.endswith(f"/{row['ask_id']}/answer")
            ) as posted:
                await card.get_by_test_id(f"chat-inline-confirm-{'ok' if ACTION == 'start' else 'cancel'}").click()
            answered = await posted.value
            assert answered.status == 202 and answered.request.post_data_json["selected"] == [ACTION]
            evidence["native_answer"] = answered.request.post_data_json
            terminal = await _wait(lambda: terminal_rows[-1] if terminal_rows else None, timeout=30)
            assert terminal, "No terminal turn"
            assert len(quote_blocks(state["chat"])) == 1
            if ACTION == "cancel":
                assert terminal["run"]["stop"]["code"] == "user_stop:quote_declined", terminal
                assert not mock_ws["submits"] and not mock_ws["uploads"] and not browser_runs
                assert "generate_image" not in dispatched_tools
                assert await snapshot(page) == inputs
                evidence["downloaded_originals"] = await originals_from_canvas(page, app_url, inputs)
                assert evidence["downloaded_originals"] == imported
                await page.screenshot(path=str(out / "03-cancel-kept-two-real-sources.png"))
            else:
                check = terminal["self_check"]
                expected_failure = False
                if expected_failure:
                    assert terminal["run"]["stop"]["code"] == "stuck:self_check_failed", terminal
                    assert (check["self_check"], check["expected"], check["generated"], check["placed"], check["missing"]) == ("fail", 2, 1, 1, 1)
                else:
                    assert terminal["status"] == "done", terminal
                    assert (check["self_check"], check["expected"], check["generated"], check["placed"], check["missing"]) == ("pass", 1, 1, 1, 0)
                    await page.get_by_text(RESULT, exact=True).wait_for(timeout=10000)
                await page.wait_for_function(
                    "() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').length===3"
                )
                shapes = await snapshot(page)
                assert shapes[:2] == inputs
                assert [item["shape"] for item in shapes] == [item["shape_id"] for item in state["placed"]]
                evidence["downloaded_originals"] = await originals_from_canvas(page, app_url, shapes)
                assert evidence["downloaded_originals"][:2] == imported
                final = evidence["downloaded_originals"][-1]
                assert final["sha256"] == mock_ws["fixture_sha256"] and final["pixels"] == list(OUT_PIXELS)
                assert final["format"] == "PNG"
                assert len(mock_ws["submits"]) == len(browser_runs) == 1 and len(mock_ws["uploads"]) == 2
                [(model, payload)] = mock_ws["submits"]
                assert model == MODEL
                assert [mock_ws["uploads"][uri]["sha256"] for uri in payload["images"]] == [item["sha256"] for item in REFS]
                assert [tool for tool in dispatched_tools if tool in {"generate_image", "wait_generation"}] == ["generate_image", "wait_generation"]
                evidence["self_check_after_real_input_replay"] = check
                evidence["disposition"] = "frozen_brief_product_regression" if expected_failure else "positive_transport_control"
                await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}); }")
                await page.screenshot(path=str(out / "03-synthetic-final-and-two-paid-inputs.png"))
            evidence.update(verified=True, final_quotes=len(quote_blocks(state["chat"])),
                            native_starts=int(ACTION == "start"), later_quotes=0,
                            supplier_submits=len(mock_ws["submits"]), supplier_uploads=len(mock_ws["uploads"]))
        finally:
            evidence.update(browser_runs=browser_runs, mcp_http=rpc, mcp_tool_dispatch=dispatched_tools, mock_supplier=mock_ws, terminal=terminal_rows,
                            planner_trace=state.get("fixture_trace"), placement=state.get("placed"))
            (out / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n")
            if not evidence["verified"]:
                await page.screenshot(path=str(out / "diagnostic.png"), timeout=5000)
            _cancel_asks(state.get("chat") or "")
            await browser.close()
