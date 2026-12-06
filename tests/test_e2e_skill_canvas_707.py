"""#707 local canvas chain. Not a provider pass.

The real built app runs in headless Chromium against the real ComfyArt routes.
Those routes talk only to a local mock WaveSpeed. Each skill card is given the
declared pixels and a size lock, then the user presses generate.

The CDN returns a PNG this file drew in memory and labeled LOCAL FIXTURE.
A matching file is placed on the canvas; the browser reads that image's
natural pixels. A different file was charged, so it is placed as returned with a
size notice (P1 hotfix #911), never dropped.
Nothing here calls a paid API or claims the picture is a real supplier result.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageDraw

from ComfyArt.api import wavespeed
from ComfyArt.api.skill_size import linkedin_decision, size_notice
from test_wavespeed import MODELS

pw = pytest.importorskip("playwright.async_api")

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = json.loads((ROOT / "tests/fixtures/wavespeed_catalog_subset.json").read_text(encoding="utf-8"))
QWEN = "wavespeed-ai/qwen-image-2.0/text-to-image"
SHOTS = ROOT / "docs/qa/707-local-canvas"
pytestmark = pytest.mark.skipif(not any((ROOT / "dist").glob("index.html")), reason="needs built dist/")

# Declared skill pixels. The pictures are solid local fixtures, not layouts and not supplier files.
SKILLS = (
    ("before-after", 1920, 1080, "16:9", (176, 48, 48)),
    ("pose-fission", 1536, 2048, "3:4", (36, 96, 168)),
    ("game-art", 1024, 1824, "9:16", (32, 128, 72)),
    ("linkedin-banner", 1584, 396, "4:1", (168, 120, 36)),
)


def _png(w: int, h: int, rgb: tuple[int, int, int], label: str) -> bytes:
    img = Image.new("RGB", (w, h), rgb)
    draw = ImageDraw.Draw(img)
    draw.text((16, 16), f"LOCAL FIXTURE {label} {w}x{h}", fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    monkeypatch.delenv("WAVESPEED_API_KEY", raising=False)
    delivery = asyncio.Event()
    delivery.set()
    state = {"submits": [], "png": _png(8, 8, (0, 0, 0), "unset"), "delivery": delivery}
    for bucket in (wavespeed._quotes, wavespeed._map_cache, wavespeed._jobs, wavespeed._submits):
        bucket.clear()
    models = [m for m in MODELS if m.get("model_id") != QWEN] + [FIXTURE[QWEN]]
    app = web.Application(client_max_size=80 * 2**20)

    async def models_route(_request):
        return web.json_response({"code": 200, "data": models})

    async def price(request):
        body = await request.json()
        return web.json_response({"code": 200, "data": {"model_id": body.get("model_id"), "price": 0.02, "unit_price": 0.02, "currency": "USD"}})

    async def submit(request):
        state["submits"].append((request.match_info["model"], await request.json()))
        return web.json_response({"code": 200, "data": {"id": f"task{len(state['submits'])}", "status": "created"}})

    async def result(request):
        await delivery.wait()
        data = {"id": request.match_info["id"], "status": "completed", "outputs": [str(request.url.with_path("/cdn/out.png").with_query(None))], "error": ""}
        return web.json_response({"code": 200, "data": data})

    async def balance(_request):
        return web.json_response({"code": 200, "data": {"balance": 10}})

    async def cdn(_request):
        return web.Response(body=state["png"], content_type="image/png")

    app.router.add_get("/api/v3/models", models_route)
    app.router.add_get("/api/v3/balance", balance)
    app.router.add_post("/api/v3/model/price", price)
    app.router.add_get("/api/v3/predictions/{id}/result", result)
    app.router.add_post("/api/v3/{model:.+}", submit)
    app.router.add_get("/cdn/out.png", cdn)
    server = TestServer(app)
    await server.start_server()
    monkeypatch.setenv("WAVESPEED_BASE_URL", str(server.make_url("")))
    monkeypatch.setenv("WAVESPEED_API_KEY", "mock-not-a-real-key")
    monkeypatch.setattr(wavespeed, "POLL_MIN", 0.0)
    wavespeed._catalog.update({"at": 0.0, "models": {}})
    yield state
    delivery.set()
    await server.close()


@pytest.fixture
async def app_url(mock_ws, monkeypatch):
    import os
    import folder_paths
    from server import PromptServer

    monkeypatch.setattr(folder_paths, "folder_names_and_paths", {}, raising=False)
    base = folder_paths.STATE["base"]
    for folder in ("input", "output", "temp", "user/default"):
        os.makedirs(base / folder, exist_ok=True)
    app = web.Application(client_max_size=200 * 2**20)
    app.router.add_routes(PromptServer.instance.routes)
    for route in PromptServer.instance.routes:
        if isinstance(route, web.RouteDef):
            app.router.add_route(route.method, "/api" + route.path, route.handler)

    async def view(request):
        query = request.query
        path = base / query.get("type", "output") / query.get("subfolder", "") / query["filename"]
        return web.FileResponse(path) if path.is_file() else web.Response(status=404)

    async def wsock(request):
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        async for _ in socket:
            pass
        return socket

    def js(value):
        async def handle(_request):
            return web.json_response(value)
        return handle

    app.router.add_get("/api/view", view)
    app.router.add_get("/ws", wsock)
    app.router.add_get("/api/queue", js({"queue_running": [], "queue_pending": []}))
    app.router.add_get("/api/settings/{id}", js(None))
    app.router.add_get("/api/userdata", js([]))
    server = TestServer(app)
    await server.start_server()
    yield str(server.make_url("/comfyart/"))
    await server.close()


async def _until(fn, timeout=25.0):
    for _ in range(int(timeout * 10)):
        if await fn():
            return
        await asyncio.sleep(0.1)
    raise AssertionError("timed out")


def _auto_banner_args() -> dict:
    """The args the linkedin auto path sends to the page. Not a hand-built card."""
    decision = linkedin_decision(
        {"prompt": "local auto banner", "skill": "linkedin-banner", "width": 1584, "height": 396},
        FIXTURE, wavespeed.load_config())
    assert "block" not in decision
    args = decision["args"]
    assert args["model"] == QWEN and args["size_lock"] is True
    assert args["size_candidates"] == [QWEN]
    assert "openai/gpt-image-2.5-flare/text-to-image" not in args["size_candidates"]
    return args


async def _boot(page, app_url: str):
    await page.add_init_script("localStorage.setItem('comfyart.lang','zh'); localStorage.setItem('comfyart.e2e','1')")
    await page.goto(app_url)
    await page.wait_for_timeout(1500)
    await page.mouse.click(28, 83)
    await page.locator(".tl-canvas").wait_for()
    await page.wait_for_timeout(800)
    if await page.locator(".ca-modal").count():
        await page.locator(".ca-modal button").nth(-2).click()
    await page.wait_for_function("() => window.__comfyartE2E && window.__comfyartE2E.listed().includes('openai/gpt-image-2.5-flare/text-to-image')")


async def test_approved_image_model_stays_fixed_in_the_built_browser(app_url, mock_ws, monkeypatch):
    from server import PromptServer
    from ComfyArt.api import mcp_commands
    from ComfyArt.api.mcp_tools._context import APPROVED_IMAGE_MAX_USD, APPROVED_IMAGE_MODEL

    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            context = await browser.new_context(viewport={"width": 1280, "height": 800})
            sockets = []
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: sockets.append(socket))
            page = await context.new_page()
            origin = urlsplit(app_url).netloc

            async def local_only(route):
                if urlsplit(route.request.url).netloc == origin:
                    await route.continue_()
                else:
                    await route.abort()

            await page.route("**/*", local_only)
            await _boot(page, app_url)
            await page.evaluate("() => window.__comfyartE2E.setPrefs({ auto: true, enabled: [] })")
            args = _auto_banner_args()
            real_requests = []
            page.on("request", lambda request: real_requests.append(request.post_data_json)
                    if request.url.endswith("/comfyart/wavespeed/run") else None)

            async def command(approved):
                return await page.evaluate("async (args) => window.__comfyartE2E.command('generate_image', args)",
                                           {**args, "approved_model": approved})

            async def server_refusal(route):
                failure = {"kind": "approved_model_changed", "message": "Mock final routing refusal", "charged_usd": 0}
                await route.fulfill(status=409, json={"error": failure})

            def assert_refused(result):
                assert result["ok"]
                refusal = result["result"]
                assert refusal["kind"] == "approved_model_changed"
                assert refusal["submitted"] is refusal["charged"] is False and "possibly_billed" not in refusal

            assert_refused(await command("offline/other-approved-model"))
            assert real_requests == [] and mock_ws["submits"] == []
            route_pattern = "**/comfyart/wavespeed/run"
            await page.route(route_pattern, server_refusal)
            assert_refused(await command(QWEN))
            await page.unroute(route_pattern, server_refusal)
            assert_refused(await command(QWEN))  # a stale page has no active command authority
            assert mock_ws["submits"] == []
            project = await page.evaluate("() => new URL(location.href).searchParams.get('project')")
            client = next(tab for tab, open_project in mcp_commands._pages.items() if open_project == project)
            monkeypatch.setitem(PromptServer.instance.sockets, client, object())

            def send(event, payload, sid):
                assert sid == client
                sockets[-1].send(json.dumps({"type": event, "data": payload}))

            monkeypatch.setattr(PromptServer.instance, "send_sync", send)
            model_token = APPROVED_IMAGE_MODEL.set(QWEN)
            price_token = APPROVED_IMAGE_MAX_USD.set(0.10)
            try:
                success = await mcp_commands.submit_command("generate_image", {**args, "approved_model": QWEN}, project)
            finally:
                APPROVED_IMAGE_MAX_USD.reset(price_token)
                APPROVED_IMAGE_MODEL.reset(model_token)
            assert success["submitted"] and success["model"] == QWEN
            assert [(r["inputs"]["model"], r["inputs"]["approved_model"]) for r in real_requests] == [(QWEN, QWEN)] * 3
            assert [bool(r.get("image_command_id")) for r in real_requests] == [False, False, True]
            assert success["ids"] == [real_requests[-1]["image_holder_id"]]
            assert [model for model, _payload in mock_ws["submits"]] == [QWEN]
        finally:
            await browser.close()


async def test_auto_entry_respects_disabled_qwen_and_does_not_call_upstream(app_url, mock_ws):
    """Agent generate_image args go through the real command handler, not a pre-filled card."""
    args = _auto_banner_args()
    async with pw.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except Exception as e:
            pytest.skip(f"chromium not available: {e}")
        page = await browser.new_page(viewport={"width": 1280, "height": 800}, locale="zh-CN")
        await _boot(page, app_url)
        listed = await page.evaluate("() => window.__comfyartE2E.listed()")
        assert QWEN not in listed
        assert "openai/gpt-image-2.5-flare/text-to-image" in listed

        async def command(payload):
            return await page.evaluate(
                """async (args) => window.__comfyartE2E.command('generate_image', args)""",
                payload,
            )

        await page.evaluate("(enabled) => window.__comfyartE2E.setPrefs({ auto: false, enabled })", listed)
        disabled = await command(args)
        assert disabled["ok"] is False
        assert "没有可用的尺寸兼容模型" in disabled["error"]
        assert "没有提交" in disabled["error"]
        assert "这次生成没有完成" not in disabled["error"]
        assert mock_ws["submits"] == []

        none = await command({**args, "model": QWEN, "size_candidates": [QWEN, "wavespeed-ai/qwen-image-2.0/edit"]})
        assert none["ok"] is False
        assert "没有可用的尺寸兼容模型" in none["error"]
        assert mock_ws["submits"] == []

        await page.evaluate("() => window.__comfyartE2E.setPrefs({ auto: true, enabled: [] })")
        allowed = await command(args)
        assert mock_ws["submits"], allowed
        model, payload = mock_ws["submits"][-1]
        assert model == QWEN
        assert payload.get("size") == "1584*396"
        assert "size_lock" not in payload
        assert all(m != "openai/gpt-image-2.5-flare/text-to-image" for m, _ in mock_ws["submits"])
        assert len(mock_ws["submits"]) == 1
        await browser.close()


async def test_default_placement_receipt_identifies_the_inserted_shape(app_url, mock_ws):
    mock_ws["png"] = _png(1584, 396, (36, 96, 168), "placement receipt")
    mock_ws["delivery"].clear()
    async with pw.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except Exception as e:
            pytest.skip(f"chromium not available: {e}")
        page = await browser.new_page(viewport={"width": 1280, "height": 800}, locale="zh-CN")
        await _boot(page, app_url)
        result = await page.evaluate(
            """async (args) => window.__comfyartE2E.command('generate_image', args)""",
            _auto_banner_args(),
        )
        assert result["ok"], result
        holder_id, = result["result"]["ids"]
        assert len(mock_ws["submits"]) == 1
        assert await page.evaluate(
            "id => !!window.__caEditor.getShape(id) && !window.__caResultsAtom.get()[id]",
            holder_id,
        )

        # Place an unrelated shape using the same local source before the job delivers.
        shared_src = "/api/view?filename=ws_task1_0.png&subfolder=wavespeed&type=output"
        await page.evaluate(
            """src => {
              const ed = window.__caEditor
              const assetId = 'asset:unrelated-1138'
              ed.createAssets([{ id: assetId, typeName: 'asset', type: 'image', meta: {}, props: {
                name: 'existing canvas copy', src, w: 1584, h: 396, mimeType: 'image/png', isAnimated: false,
              } }])
              ed.createShape({ id: 'shape:unrelated-1138', type: 'image', x: 80, y: 80,
                props: { assetId, w: 400, h: 100 } })
            }""",
            shared_src,
        )
        mock_ws["delivery"].set()
        await page.wait_for_function("id => window.__caResultsAtom.get()[id]?.srcs.length === 1", arg=holder_id)
        snapshot = await page.evaluate(
            """id => {
              const ed = window.__caEditor
              const shape = ed.getSelectedShapes()[0]
              const asset = ed.getAsset(shape.props.assetId)
              const alias = ed.getShape('shape:unrelated-1138')
              return {
                hasHolder: !!ed.getShape(id),
                result: window.__caResultsAtom.get()[id],
                inserted: { shapeId: shape.id, assetId: asset.id, kind: asset.type, src: asset.props.src },
                aliasSrc: ed.getAsset(alias.props.assetId).props.src,
              }
            }""",
            holder_id,
        )
        assert not snapshot["hasHolder"]
        assert snapshot["inserted"]["shapeId"] != "shape:unrelated-1138"
        assert snapshot["inserted"]["assetId"] != "asset:unrelated-1138"
        assert snapshot["aliasSrc"] == snapshot["inserted"]["src"] == shared_src
        assert snapshot["result"]["srcs"] == [shared_src]
        if output_dir := os.environ.get("PLACED_OUTPUT_1138_EVIDENCE"):
            out = Path(output_dir)
            out.mkdir(parents=True, exist_ok=True)
            (out / "placement.json").write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
            await page.screenshot(path=str(out / "placement.png"))
        assert snapshot["result"].get("placedOutputs") == [snapshot["inserted"]]
        await browser.close()


async def test_skill_cards_place_matching_fixture_and_place_a_different_one_with_notice(app_url, mock_ws):
    """Real generate button, local fixture file, canvas pixels; a mismatch is placed with a notice (#911 P1)."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    async with pw.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except Exception as e:
            pytest.skip(f"chromium not available: {e}")
        page = await browser.new_page(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
        await page.goto(app_url)
        await page.wait_for_timeout(1500)
        await page.mouse.click(28, 83)  # home: new project
        await page.locator(".tl-canvas").wait_for()
        await page.wait_for_timeout(1200)
        if await page.locator(".ca-modal").count():
            await page.locator(".ca-modal button").nth(-2).click()
        await page.wait_for_function("() => window.__caEditor")

        for skill, width, height, ratio, rgb in SKILLS:
            await _case(page, mock_ws, skill, width, height, ratio, rgb, match=True)
            await _case(page, mock_ws, skill, width, height, ratio, rgb, match=False)
        await browser.close()


async def _case(page, mock_ws, skill, width, height, ratio, rgb, match: bool):
    wrong = (2048, 682)
    fw, fh = (width, height) if match else wrong
    mock_ws["png"] = _png(fw, fh, rgb if match else (20, 20, 20), skill if match else f"{skill}-wrong")
    before = len(mock_ws["submits"])
    await page.evaluate("() => { const ed = window.__caEditor; ed.selectAll(); ed.deleteShapes(ed.getSelectedShapeIds()) }")
    await page.get_by_role("button", name="图像生成").first.click()
    await page.locator(".ca-gen__prompt").wait_for()
    await page.evaluate(
        """([skill, width, height, ratio, model]) => {
          const ed = window.__caEditor
          const id = ed.getSelectedShapeIds()[0]
          const shape = ed.getShape(id)
          ed.updateShape({
            id, type: 'generator',
            props: { ...shape.props, prompt: 'local fixture ' + skill, resolution: 'custom', ratio, cw: width, ch: height, w: width, h: height },
            meta: { ...shape.meta, pixelSize: [width, height], sizeLockModel: model, quiet: false },
          })
        }""",
        [skill, width, height, ratio, QWEN],
    )
    await page.locator(".ca-gen__send").click()
    await _until(lambda: _async(len(mock_ws["submits"]) == before + 1))
    model, payload = mock_ws["submits"][-1]
    assert model == QWEN, skill
    assert payload.get("size") == f"{width}*{height}", (skill, payload)
    assert "size_lock" not in payload

    if match:
        await _until(lambda: _images(page), 25)
        await page.wait_for_timeout(600)
        natural = await page.evaluate(
            """async () => {
              const img = document.querySelector('.tl-image img, img.tl-image')
              if (!img) return null
              await img.decode()
              return [img.naturalWidth, img.naturalHeight]
            }"""
        )
        asset = await page.evaluate(
            """() => {
              const ed = window.__caEditor
              const shapes = ed.getCurrentPageShapes().filter((s) => s.type === 'image')
              const shape = shapes.at(-1)
              const bound = shape && ed.getAsset(shape.props.assetId)
              const all = ed.store.allRecords().filter((r) => r.typeName === 'asset' && r.type === 'image').map((r) => [r.props.w, r.props.h, r.props.src])
              return { bound: bound ? [bound.props.w, bound.props.h] : null, all, n: shapes.length }
            }"""
        )
        assert natural == [width, height], (skill, natural)
        assert asset["bound"] == [width, height], (skill, asset)
        await _close_toasts(page)
        await page.screenshot(path=str(SHOTS / f"{skill}-placed.png"))
    else:
        # P1 hotfix (#911): the file was charged, so it is placed as returned (no stretch, no crop)
        # and a size notice is shown. It is never dropped.
        await _until(lambda: _images(page), 25)
        await page.wait_for_timeout(600)
        # The asset file itself (tldraw may render a smaller DOM variant of a wide image).
        placed = await page.evaluate(
            """async () => {
              const ed = window.__caEditor
              const shape = ed.getCurrentPageShapes().filter((s) => s.type === 'image').at(-1)
              const asset = shape && ed.getAsset(shape.props.assetId)
              if (!asset) return null
              const img = new Image()
              img.src = asset.props.src
              await img.decode()
              return { asset: [asset.props.w, asset.props.h], natural: [img.naturalWidth, img.naturalHeight] }
            }"""
        )
        assert placed and placed["natural"] == [wrong[0], wrong[1]], (skill, placed)
        assert placed["asset"] == [wrong[0], wrong[1]], (skill, placed)
        assert await page.locator(".ca-gen-card__error").count() == 0
        expected = size_notice((width, height), wrong)["zh"]
        await _until(lambda: _toast(page, expected), 10)
        # #905: with the notice toast showing, the generator panel input and send button stay clickable.
        assert await page.get_by_role("button", name="关闭").count() > 0
        # The finished generator was replaced by its image. Open another panel
        # while the notice is still visible; test real actionability, not a stale node.
        await page.get_by_role("button", name="图像生成").first.click()
        await page.locator(".ca-gen__prompt").fill("next local fixture")
        assert await page.get_by_role("button", name="关闭").count() > 0
        await page.locator(".ca-gen__prompt").click(trial=True, timeout=5000)
        await page.locator(".ca-gen__send").click(trial=True, timeout=5000)
        assert len(mock_ws["submits"]) == before + 1  # trial clicks submit nothing
        await _close_toasts(page)
        await page.screenshot(path=str(SHOTS / f"{skill}-placed-with-notice.png"))


async def _close_toasts(page):
    for _ in range(8):
        button = page.get_by_role("button", name="关闭")
        if await button.count() == 0:
            return
        await button.first.click()


async def _async(value):
    return value


async def _images(page):
    return await page.locator(".tl-image").count() >= 1


async def _error(page):
    return await page.locator(".ca-gen-card__error").count() >= 1


async def _toast(page, text):
    return any(text in t for t in await page.locator(".tlui-toast__title").all_inner_texts())
