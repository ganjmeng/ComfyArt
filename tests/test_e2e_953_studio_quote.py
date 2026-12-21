"""#953 Full App regressions (mock WaveSpeed / scripted LLM only, $0).

Studio: the model the user checked must be the one submitted (stale Auto
model_choice must not override it). Agent: quote-card copy and task-history
attribution must agree with the model that actually ran.

Set CA_953_SHOTS to write review screenshots (native Full App UI, including
quote cards and real hover tips). Tracked docs/qa PNGs are not written.
"""
from __future__ import annotations

import copy
import io
import json
import os
import re
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageDraw

from ComfyArt.api import wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.providers import BotEvent, register_provider
from conftest import FakeProvider, write_settings
from test_wavespeed import MODELS

pw = pytest.importorskip("playwright.async_api")

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = json.loads((ROOT / "tests/fixtures/wavespeed_catalog_subset.json").read_text(encoding="utf-8"))
SHOT = Path(os.environ.get("CA_953_SHOTS", "/tmp/953-fullapp/new-tip"))
QEDIT = "wavespeed-ai/qwen-image-2.0/edit"
FLARE = "openai/gpt-image-2.6-flare/text-to-image"
GPT2 = "openai/gpt-image-2/text-to-image"
pytestmark = pytest.mark.skipif(not any((ROOT / "dist").glob("index.html")), reason="needs built dist/")


async def _launch(p):
    """Firefox for the QA / design harness when installed; Chromium ($0) elsewhere."""
    try:
        return await p.firefox.launch()
    except Exception as firefox_error:
        try:
            return await p.chromium.launch()
        except Exception as chromium_error:
            pytest.skip(f"no Playwright browser: firefox={firefox_error}; chromium={chromium_error}")


def _label_png(path: Path, w: int, h: int, rgb: tuple[int, int, int], label: str) -> bytes:
    img = Image.new("RGB", (w, h), rgb)
    ImageDraw.Draw(img).text((16, 16), label, fill=(255, 255, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = path
    img.save(buf, format="PNG")
    return path.read_bytes()


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    monkeypatch.delenv("WAVESPEED_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("KIE_API_KEY", raising=False)
    out = _label_png(SHOT / "mock-result.png", 1024, 1024, (32, 96, 64), "MOCK #953 (no paid call)")
    state = {"submits": [], "uploads": 0, "png": out}
    for bucket in (wavespeed._quotes, wavespeed._map_cache, wavespeed._jobs, wavespeed._submits):
        bucket.clear()
    models = list({m["model_id"]: m for m in MODELS + list(FIXTURE.values())}.values())
    app = web.Application(client_max_size=80 * 2**20)

    async def models_route(_request):
        return web.json_response({"code": 200, "data": models})

    async def price(request):
        body = await request.json()
        return web.json_response({"code": 200, "data": {"model_id": body.get("model_id"), "price": 0.02, "unit_price": 0.02, "currency": "USD"}})

    async def upload(request):
        state["uploads"] += 1
        name = f"up{state['uploads']}.png"
        reader = await request.multipart()
        async for part in reader:
            data = await part.read()
            if part.name == "file" and "capture_uploads" in state:
                state["capture_uploads"][name] = bytes(data)
        return web.json_response({"code": 200, "data": {"download_url": str(request.url.with_path(f"/cdn/{name}").with_query(None))}})

    async def submit(request):
        state["submits"].append((request.match_info["model"], await request.json()))
        return web.json_response({"code": 200, "data": {"id": f"task{len(state['submits'])}", "status": "created"}})

    async def result(request):
        data = {"id": request.match_info["id"], "status": "completed",
                "outputs": [str(request.url.with_path("/cdn/out.png").with_query(None))], "error": ""}
        return web.json_response({"code": 200, "data": data})

    async def balance(_request):
        return web.json_response({"code": 200, "data": {"balance": 10}})

    async def cdn(_request):
        return web.Response(body=state["png"], content_type="image/png")

    app.router.add_get("/api/v3/models", models_route)
    app.router.add_get("/api/v3/balance", balance)
    app.router.add_post("/api/v3/model/price", price)
    app.router.add_post("/api/v3/media/upload/binary", upload)
    app.router.add_get("/api/v3/predictions/{id}/result", result)
    app.router.add_post("/api/v3/{model:.+}", submit)
    app.router.add_get("/cdn/out.png", cdn)
    app.router.add_get("/cdn/{name}", cdn)
    server = TestServer(app)
    await server.start_server()
    monkeypatch.setenv("WAVESPEED_BASE_URL", str(server.make_url("")))
    monkeypatch.setenv("WAVESPEED_API_KEY", "mock-not-a-real-key")
    monkeypatch.setattr(wavespeed, "POLL_MIN", 0.0)
    wavespeed._catalog.update({"at": 0.0, "models": {}})
    original = wavespeed.load_config

    def fixture_config():
        cfg = copy.deepcopy(original())
        for feature, mid in (
            ("text_to_image", "wavespeed-ai/qwen-image-2.0/text-to-image"),
            ("image_edit", QEDIT),
        ):
            rows = cfg["features"][feature]["models"]
            if not any(m["id"] == mid for m in rows):
                rows.append({"id": mid})
        return cfg

    monkeypatch.setattr(wavespeed, "load_config", fixture_config)
    monkeypatch.setattr(canvas, "load_config", fixture_config)
    yield state
    await server.close()


@pytest.fixture
async def app_url(mock_ws, monkeypatch):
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

    async def upload_image(request):
        form = await request.post()
        f, sub, kind = form["image"], form.get("subfolder", ""), form.get("type", "input")
        target = base / kind / sub / f.filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(f.file.read())
        return web.json_response({"name": f.filename, "subfolder": sub, "type": kind})

    async def ud_get(request):
        path = base / "user/default" / request.match_info["file"]
        return web.FileResponse(path) if path.is_file() else web.Response(status=404)

    async def ud_post(request):
        path = base / "user/default" / request.match_info["file"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(await request.read())
        return web.json_response(request.match_info["file"])

    app.router.add_get("/api/userdata/{file:.+}", ud_get)
    app.router.add_post("/api/userdata/{file:.+}", ud_post)
    app.router.add_post("/api/upload/image", upload_image)
    app.router.add_get("/api/view", view)
    app.router.add_get("/ws", wsock)
    app.router.add_get("/api/queue", js({"queue_running": [], "queue_pending": []}))
    app.router.add_get("/api/settings/{id}", js(None))
    app.router.add_get("/api/userdata", js([]))
    server = TestServer(app)
    await server.start_server()
    monkeypatch.setattr(PromptServer.instance, "port", server.port)
    yield str(server.make_url("/comfyart/"))
    await server.close()


class ChoiceProvider(FakeProvider):
    id = "fake-953"
    label = "Fake953"

    def __init__(self, args: dict, user: str):
        super().__init__()
        self.args, self.user = dict(args), user
        self.results: list = []
        self.quote = None

    async def send(self, turn, emit, handle):
        import aiohttp
        from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID
        from ComfyArt.bot.local_llm import LocalLlmProvider
        from ComfyArt.bot.plan_quote import build_quote

        async def price(model, inputs):
            return 0.02

        async def models(feature):
            return []

        token = BOT_CHAT_ID.set(turn.chat_id)
        try:
            self.quote = await build_quote(
                [{"text": "MOCK #953", "tool": "generate_image", "model": self.args.get("model") or "",
                  "arguments": self.args}],
                turn.lang, threshold=0.0, pricer=price, models_for=models, router=canvas.quote_route,
            )
        finally:
            BOT_CHAT_ID.reset(token)
        assert self.quote
        go = await LocalLlmProvider._confirm_plan(self, self.quote.ask_spec(), turn, handle)
        if go != "start":
            return self.result

        async def call(name, arguments, idx):
            await emit(BotEvent(t="tool_use", id=str(idx), name=name, input=arguments))
            async with aiohttp.ClientSession() as http:
                async with http.post(turn.mcp_endpoint, json={"jsonrpc": "2.0", "id": idx, "method": "tools/call",
                                                              "params": {"name": name, "arguments": arguments}}) as r:
                    res = await r.json()
            txt = res.get("result", {}).get("content", [{}])[0].get("text", "")
            await emit(BotEvent(t="tool_result", id=str(idx), name=name, text=txt,
                                is_error=res.get("result", {}).get("isError", False)))
            return json.loads(txt)

        gen = await call("generate_image", self.args, 1)
        self.results.append(gen)
        if gen.get("ids"):
            self.results.append(await call("wait_generation", {"ids": gen["ids"], "timeout_s": 30}, 2))
        await emit(BotEvent(t="delta", text="MOCK #953: image placed."))
        return self.result


async def test_studio_native_image_ratios(app_url, mock_ws):
    model = "google/nano-banana-3/text-to-image"
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 960})
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            await page.goto(app_url + "?project=native-ratios&new=1")
            await page.locator(".tl-canvas").wait_for()
            await page.keyboard.press("Escape")
            await page.locator(".ca-dock .ca-split .ca-bar__btn").first.click()
            await page.locator(".ca-gen__foot [data-pill=model]").click()
            menu = page.get_by_test_id("model-menu")
            switch = menu.get_by_role("switch")
            if await switch.get_attribute("aria-checked") == "true":
                await switch.click()
            await menu.locator(f'button[title="{model}"]').click()
            settings = page.locator(".ca-gen__foot [data-pill=settings]")
            await settings.click()
            panel = page.locator(".ca-gen__settings")
            await panel.get_by_text("8K", exact=True).click()
            ratios = await panel.locator(".ca-gen__ratio").all_text_contents()
            if os.getenv("CA_953_SHOTS"):
                await panel.screenshot(path=SHOT / "native-ratios.png", animations="disabled")
            assert {"1:4", "4:1", "1:8", "8:1"} <= set(ratios)
            assert "9:21" not in ratios and len(ratios) == len(set(ratios))
            await panel.get_by_text("1:8", exact=True).click()
            await settings.click()
            await page.locator(".ca-gen__prompt").fill("A long vertical scroll of lotus flowers")
            await settings.click()
            # Reference edits have a separate catalog row. The same card must
            # switch to the edit options and back without changing its main model.
            await settings.click()
            await page.locator(".ca-gen__foot [data-pill=model]").click()
            await menu.locator(".ca-panel__chip").nth(1).click()
            await menu.locator('button[title="openai/gpt-image-2/edit"]').click()
            await page.keyboard.press("Escape")
            await page.locator(".ca-gen input[type=file]").set_input_files(str(SHOT / "mock-result.png"))
            ref = page.locator(".ca-gen__ref")
            await pw.expect(ref).to_be_visible()
            await settings.click()
            await pw.expect(panel.get_by_text("1:3", exact=True)).to_be_visible()
            await pw.expect(panel.get_by_text("1:8", exact=True)).to_have_count(0)
            await settings.click()
            send = page.locator(".ca-gen__send")
            if os.getenv("CA_953_SHOTS"):
                await page.locator(".ca-gen").screenshot(path=SHOT / "reference-size.png", animations="disabled")
            await pw.expect(send).to_be_disabled(timeout=1500)
            notice = page.get_by_test_id("gen-notice")
            await pw.expect(notice).to_contain_text("8K")
            await pw.expect(notice).to_contain_text("1:8")
            await page.locator(".ca-gen__prompt").press("Enter")
            await ref.hover()
            await ref.get_by_role("button", name="Remove", exact=True).click()
            await pw.expect(send).to_be_enabled()
            await pw.expect(settings).to_contain_text("8K · 1:8")
            assert not mock_ws["submits"]
        finally:
            await browser.close()


async def test_studio_native_reference_limit(app_url, mock_ws):
    import folder_paths

    model = "google/nano-banana-3/text-to-image"
    files = [f"tile-{i}.png" for i in range(15)]
    for i, name in enumerate(files):
        Image.new("RGB", (64, 64), (28 + i * 13, 96, 191 - 8 * i)).save(folder_paths.STATE["base"] / "input" / name)
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 960})
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            await page.goto(app_url + "?project=native-limit&new=1")
            await page.locator(".tl-canvas").wait_for()
            await page.keyboard.press("Escape")
            await page.locator(".ca-dock .ca-split .ca-bar__btn").first.click()
            prompt = page.locator(".ca-gen__prompt")
            await prompt.fill("Compose a textile collection from all the supplied samples")
            await page.evaluate("""([workflow, files]) => {
                const e = window.__caEditor
                const s = e.getOnlySelectedShape()
                const [base, ...refs] = files.map(filename => '/api/view?filename=' + filename + '&type=input')
                e.updateShape({id:s.id, type:s.type, props:{workflow},
                    meta:{...s.meta, base, refs, colors:['#002266'], refModes:{[refs.at(-1)]:'style'}}})
            }""", [model, files])
            refs = page.locator(".ca-gen__ref").filter(has=page.locator(".ca-gen__refnum"))
            send = page.locator(".ca-gen__send")
            await pw.expect(refs).to_have_count(14)
            await pw.expect(page.get_by_test_id("gen-notice")).to_contain_text("14")
            if os.getenv("CA_953_SHOTS"):
                await page.locator(".ca-gen").screenshot(path=SHOT / "reference-limit.png", animations="disabled")
            await pw.expect(send).to_be_disabled(timeout=1500)
            assert await page.locator(".ca-gen__refs").evaluate("""row => {
                const cards = [...row.querySelectorAll('.ca-gen__ref')]
                return cards.length === 15 && cards.every(el => el.offsetWidth >= 56)
                    && row.scrollWidth <= row.clientWidth
            }""")
            await prompt.press("Enter")
            await pw.expect(refs).to_have_count(14)
            await refs.first.hover()
            await refs.first.get_by_role("button", name="Remove", exact=True).click()
            await pw.expect(send).to_be_enabled()
            async with page.expect_request("**/comfyart/wavespeed/run") as pending:
                await send.click()
            inputs = (await pending.value).post_data_json["inputs"]
            assert inputs["images"] == [f"{name} [input]" for name in [files[0], *files[2:]]]
            assert "rendering of image 14" in inputs["prompt"] and "#002266" in inputs["prompt"]
        finally:
            await browser.close()


async def test_agent_preserves_all_requested_edit_references(app_url, mock_ws):
    import folder_paths

    model = "openai/gpt-image-2/text-to-image"
    edit = "alibaba/qwen-image-3.0/edit"  # Catalog allows three inputs including the base.
    names = ["subject", "style", "layout", "emblem"]
    urls = []
    for name in names:
        file = folder_paths.STATE["base"] / "input" / f"{name}.png"
        _label_png(file, 144, 96, (34, 75, 71), name)
        urls.append(f"/api/view?filename={file.name}&type=input")
    args = {"prompt": "Keep the original object and emblem.", "model": model, "edit_model": edit,
            "base": urls[0], "refs": urls[1:], "ref_modes": ["style", "composition", "content"]}
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.e2e','1')")
            await page.goto(app_url + "?project=agent-capacity&new=1")
            await page.locator(".tl-canvas").wait_for()
            await page.wait_for_function("(model) => window.__comfyartE2E?.listed().includes(model)", arg=model)
            command = "(args) => window.__comfyartE2E.command('generate_image', args)"
            attempts = []
            page.on("request", lambda r: attempts.append(r.post_data_json["inputs"]["images"])
                    if r.url.endswith("/comfyart/wavespeed/run") else None)
            result = await page.evaluate(command, args)
            assert not result["ok"] and "3" in result["error"] and "4" in result["error"], result
            assert not attempts and mock_ws["uploads"] == 0 and not mock_ws["submits"]
            short = {**args, "refs": urls[2:], "ref_modes": ["composition", "content"]}
            started = await page.evaluate(command, short)
            assert started["ok"], started
            assert attempts == [["subject.png [input]", "layout.png [input]", "emblem.png [input]"]]
            assert mock_ws["submits"][0][0] == edit
        finally:
            await browser.close()


async def test_canvas_explicit_nano_banana_3_reference_routes(app_url, mock_ws):
    import folder_paths

    model = "google/nano-banana-3/text-to-image"
    inputs = folder_paths.STATE["base"] / "input"
    for name, color in (("base.png", "red"), ("style.png", "blue")):
        Image.new("RGB", (64, 64), color).save(inputs / name)
    base = "/api/view?filename=base.png&type=input"
    ref = "/api/view?filename=style.png&type=input"
    args = {"prompt": "Render this subject in the reference style.", "model": model,
            "resolution": "4k", "ratio": "8:1", "output_format": "jpeg", "refs": [ref]}
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page(viewport={"width": 1600, "height": 1000})
            await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.e2e','1')")
            await page.goto(app_url + "?project=ref-order&new=1")
            await page.locator(".tl-canvas").wait_for()
            await page.wait_for_function("(model) => window.__comfyartE2E?.listed().includes(model)", arg=model)

            command = "(args) => window.__comfyartE2E.command('generate_image', args)"
            async with page.expect_request("**/comfyart/wavespeed/run") as pending:
                started = await page.evaluate(command, {**args, "base": base, "ref_modes": ["style"]})
                assert started["ok"], started
            assert (await pending.value).post_data_json["inputs"]["images"] == ["base.png [input]", "style.png [input]"]
            [(submitted_model, payload)] = mock_ws["submits"]
            assert submitted_model == "google/nano-banana-3/edit"
            assert payload["resolution"] == "4k"
            assert payload["aspect_ratio"] == "8:1"
            assert payload["output_format"] == "jpeg"
            assert [url.rsplit("/", 1)[-1] for url in payload["images"]] == ["up1.png", "up2.png"]
            assert "rendering of image 2" in payload["prompt"]
            assert "rendering of image 1" not in payload["prompt"]

            rejected = await page.evaluate(command, {**args, "ref_modes": ["canny"]})
            assert not rejected["ok"], rejected
            assert "Nano Banana 3" in rejected["error"], rejected
            assert "canny" in rejected["error"].lower(), rejected
            rejected = await page.evaluate(command, {**args, "base": base, "refs": [ref] * 14})
            assert not rejected["ok"] and "14" in rejected["error"], rejected
            assert mock_ws["uploads"] == 2
            panorama = {"prompt": "Vertical ink scroll", "model": model, "resolution": "8k", "output_format": "png"}
            rejected = await page.evaluate(command, {**panorama, "ratio": "1:13"})
            assert not rejected["ok"], rejected
            assert mock_ws["submits"] == [(submitted_model, payload)]
            started = await page.evaluate(command, {**panorama, "ratio": "1:8"})
            assert started["ok"], started
            assert len(mock_ws["submits"]) == 2
            endpoint, vertical = mock_ws["submits"][-1]
            assert endpoint == model
            assert (vertical["aspect_ratio"], vertical["resolution"], vertical["output_format"]) == ("1:8", "8k", "png")
        finally:
            await browser.close()


async def test_canvas_nano_banana_3_submits_native_base_and_reference_crops(app_url, mock_ws):
    import folder_paths

    model = "google/nano-banana-3/text-to-image"
    source = Image.new("RGB", (80, 64))
    for y in range(4):
        for x in range(5):
            source.paste((25 + 41 * x, 35 + 57 * y, 15 + 21 * (x + y)),
                         (16 * x, 16 * y, 16 * (x + 1), 16 * (y + 1)))
    filename = "native-crops-source.png"
    source.save(folder_paths.STATE["base"] / "input" / filename)
    mock_ws["capture_uploads"] = {}
    boxes = [(8, 8, 48, 40), (32, 16, 72, 56), (0, 32, 64, 64)]

    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page(viewport={"width": 1600, "height": 1000})
            await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.e2e','1')")
            await page.goto(app_url + "?project=native-crops&new=1")
            await page.wait_for_function("(model) => window.__comfyartE2E?.listed().includes(model)", arg=model)

            async def command(name, **args):
                reply = await page.evaluate("([name, args]) => window.__comfyartE2E.command(name, args)", [name, args])
                assert reply["ok"], reply
                return reply["result"]

            frame = (await command("create_frame", width=400, height=240))["id"]
            original = await command("place_image", id="loose:0", frame=frame, x=0, y=0, width=80, height=64,
                                     _attached_image=f"/api/view?filename={filename}&type=input",
                                     crop=dict(left=0, top=0, right=1, bottom=1))
            crop_ids = []
            for i, ((left, top, right, bottom), scale) in enumerate(zip(boxes, (0.5, 2, 1), strict=True)):
                width, height = right - left, bottom - top
                placed = await command("place_image", id=original["id"], frame=frame, x=100 + i * 100, y=0,
                                       width=width * scale, height=height * scale,
                                       crop=dict(left=left / 80, top=top / 64, right=right / 80, bottom=bottom / 64))
                assert (placed["crop_width_px"], placed["crop_height_px"]) == (width, height)
                assert placed["scale_x"] == placed["scale_y"] == scale
                crop_ids.append(placed["id"])

            # tldraw stores crop coordinates in mirrored space. Reflect the whole source before slicing.
            await page.evaluate("""id => window.__caEditor.updateShape({
                id, type: 'image', props: {flipX: true, flipY: true}
            })""", crop_ids[2])
            async with page.expect_request("**/comfyart/wavespeed/run") as pending:
                await command("generate_image", prompt="Restyle the subject and follow the layout.", model=model,
                              base=crop_ids[0], refs=crop_ids[1:], ref_modes=["style", "composition"])
            local_inputs = (await pending.value).post_data_json["inputs"]["images"]
            assert len(local_inputs) == len(set(local_inputs)) == 3
            [(endpoint, payload)] = mock_ws["submits"]
            assert endpoint == "google/nano-banana-3/edit"
            names = [url.rsplit("/", 1)[-1] for url in payload["images"]]
            assert names == ["up1.png", "up2.png", "up3.png"]
            assert "rendering of image 2" in payload["prompt"]
            assert "composition of image 3" in payload["prompt"]
            sheets = (source, source, source.transpose(Image.Transpose.ROTATE_180))
            for name, sheet, box in zip(names, sheets, boxes, strict=True):
                with Image.open(io.BytesIO(mock_ws["capture_uploads"][name])) as uploaded:
                    expected = sheet.crop(box)
                    assert uploaded.size == expected.size
                    assert uploaded.convert("RGB").tobytes() == expected.tobytes()

            # A subpixel selection must never fall back to sending the entire sheet.
            tiny = await command("place_image", id=original["id"], frame=frame, x=0, y=100, width=1, height=1,
                                 crop=dict(left=0, top=0, right=0.5 / 80, bottom=0.5 / 64))
            rejected = await page.evaluate("args => window.__comfyartE2E.command('generate_image', args)",
                                           {"model": model, "prompt": "Use this detail.", "refs": [tiny["id"]]})
            assert not rejected["ok"] and "crop" in rejected["error"], rejected
            assert mock_ws["uploads"] == 3 and len(mock_ws["submits"]) == 1
        finally:
            await browser.close()


async def test_agent_upscale_requires_native_resolution_for_scaled_image(app_url, mock_ws):
    import folder_paths

    model = "google/nano-banana-3/upscale"
    filename = "native-upscale-source.png"
    Image.new("RGB", (2048, 1024), (32, 96, 64)).save(folder_paths.STATE["base"] / "input" / filename)

    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page()
            await page.route(re.compile(r"^https?://(?!127\.0\.0\.1:)"), lambda route: route.abort())
            await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.e2e','1')")
            await page.goto(app_url + "?project=native-upscale&new=1")
            await page.wait_for_function("id => window.__comfyartE2E?.listed().includes(id)", arg=GPT2)
            command = "([name, args]) => window.__comfyartE2E.command(name, args)"
            frame = await page.evaluate(command, ["create_frame", {"width": 400, "height": 240}])
            placed = await page.evaluate(command, ["place_image", {
                "id": "loose:0", "frame": frame["result"]["id"], "x": 0, "y": 0, "width": 256, "height": 128,
                "_attached_image": f"/api/view?filename={filename}&type=input",
                "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1},
            }])
            assert placed["ok"], placed
            assert placed["result"]["scale_x"] == placed["result"]["scale_y"] == 0.125
            args = {"id": placed["result"]["id"], "model": model, "factor": 2}
            rejected = await page.evaluate(command, ["upscale_image", args])
            assert not rejected["ok"] and "4k" in rejected["error"].lower(), (rejected, mock_ws["submits"])
            assert not mock_ws["submits"] and mock_ws["uploads"] == 0

            started = await page.evaluate(command, ["upscale_image", {**args, "resolution": "4k"}])
            assert started["ok"], started
            [(endpoint, payload)] = mock_ws["submits"]
            assert (endpoint, payload["resolution"]) == (model, "4k")
        finally:
            await browser.close()


async def test_studio_manual_gpt_image_2_is_the_submitted_model(app_url, mock_ws):
    """Full App Studio: Auto off, GPT Image 2 checked → that id is the sole submit."""
    SHOT.mkdir(parents=True, exist_ok=True)
    mock_ws["png"] = _label_png(SHOT / "studio-mock.png", 1024, 1024, (32, 96, 64), "MOCK #953 studio")
    intended = GPT2
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        page = await browser.new_page(viewport={"width": 1600, "height": 1000})
        await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.e2e','1')")
        await page.goto(app_url)
        await page.wait_for_timeout(1000)
        await page.mouse.click(28, 83)
        await page.locator(".tl-canvas").wait_for()
        await page.wait_for_timeout(600)
        if await page.locator(".ca-modal").count():
            await page.keyboard.press("Escape")
        await page.locator(".ca-dock .ca-split .ca-bar__btn").first.click()
        await page.locator(".ca-gen__prompt").wait_for()
        await page.locator(".ca-gen__prompt").fill("a cup of coffee on a table")
        await page.wait_for_timeout(1600)
        await page.locator(".ca-gen [data-pill=model], .ca-genpanel [data-pill=model], .ca-gen__foot [data-pill=model]").first.click()
        menu = page.get_by_test_id("model-menu")
        await menu.wait_for()
        switch = menu.locator("[role=switch]")
        if await switch.get_attribute("aria-checked") == "true":
            await switch.click()
        row = menu.locator('button[title="' + intended + '"]')
        await row.scroll_into_view_if_needed()
        await row.click()
        modelbutton = page.locator(".ca-gen__foot [data-pill=model]")
        assert await modelbutton.get_attribute("data-model") == intended
        await page.wait_for_timeout(1000)
        await modelbutton.click()
        await page.screenshot(path=str(SHOT / "studio-en-manual-selected.png"))
        await page.keyboard.press("Escape")
        await page.locator(".ca-gen__send").click()
        for _ in range(100):
            if mock_ws["submits"]:
                break
            b = page.locator(".ca-modal .ca-panel__primary")
            if await b.count() and await b.first.is_visible():
                await b.first.click()
            await page.wait_for_timeout(150)
        await page.wait_for_timeout(800)
        await page.screenshot(path=str(SHOT / "studio-en-submitted.png"))
        await browser.close()
        assert len(mock_ws["submits"]) == 1, mock_ws["submits"]
        assert mock_ws["submits"][0][0] == intended


@pytest.mark.parametrize("lang", ["zh", "en"])
async def test_studio_manual_pick_of_the_same_model_after_auto_is_manual(app_url, mock_ws, lang):
    """#953 QA HOLD: Auto estimate (Flare) → Auto off → user checks the same Flare id → Generate.

    The submitted model must not change, and the estimate / result source must be the
    user's manual pick (no Auto), in zh and en. Full App mock, $0.
    """
    SHOT.mkdir(parents=True, exist_ok=True)
    mock_ws["png"] = _label_png(SHOT / f"studio-same-mock-{lang}.png", 1024, 1024, (32, 96, 64), "MOCK #953 same-id")
    estimates: list[dict] = []
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        page = await browser.new_page(viewport={"width": 1600, "height": 1000})
        await page.add_init_script(
            f"localStorage.setItem('comfyart.lang','{lang}'); localStorage.setItem('comfyart.e2e','1')")

        async def watch_estimate(route):
            response = await route.fetch()
            try:
                body = await response.json()
            except Exception:
                body = {}
            estimates.append({"request": route.request.post_data_json, "response": body})
            await route.fulfill(response=response)

        await page.route("**/comfyart/wavespeed/estimate", watch_estimate)
        await page.goto(app_url)
        await page.wait_for_timeout(1000)
        await page.mouse.click(28, 83)
        await page.locator(".tl-canvas").wait_for()
        await page.wait_for_timeout(600)
        if await page.locator(".ca-modal").count():
            await page.keyboard.press("Escape")
        await page.locator(".ca-dock .ca-split .ca-bar__btn").first.click()
        await page.locator(".ca-gen__prompt").wait_for()
        await page.locator(".ca-gen__prompt").fill("a cup of coffee on a table")
        # 1) wait for the Auto estimate: the card is on Auto · Flare before the user acts
        await page.wait_for_function(
            "() => { const e = document.querySelector('[data-testid=auto-model-label]');"
            " return !!e && (e.textContent || '').includes('Auto') }", timeout=30000)
        modelbutton = page.locator(".ca-gen__foot [data-pill=model]")
        assert await modelbutton.get_attribute("data-auto") == "true"
        # 2) Auto off, then explicitly check the same Flare row
        await modelbutton.click()
        menu = page.get_by_test_id("model-menu")
        await menu.wait_for()
        switch = menu.locator("[role=switch]")
        assert await switch.get_attribute("aria-checked") == "true"
        await switch.click()
        assert await switch.get_attribute("aria-checked") != "true"
        row = menu.locator('button[title="' + FLARE + '"]')
        await row.scroll_into_view_if_needed()
        await row.click()
        assert await modelbutton.get_attribute("data-model") == FLARE
        assert await modelbutton.get_attribute("data-auto") is None
        # 3) after Auto off + the explicit same-id pick, the estimate for this card is a user
        #    pick, not the old Auto record. (The first Auto estimate above is auto=true.)
        assert any(
            ((e.get("response") or {}).get("model_choice") or {}).get("auto") is True for e in estimates
        ), [e.get("request") for e in estimates]
        manual: list[dict] = []
        for _ in range(100):
            manual = [e for e in estimates
                      if ((e.get("response") or {}).get("model_choice") or {}).get("model") == FLARE
                      and ((e.get("response") or {}).get("model_choice") or {}).get("auto") is False]
            if manual:
                break
            await page.wait_for_timeout(100)
        assert manual, [e.get("request") for e in estimates]
        assert manual[-1]["response"]["model"] == FLARE
        label = page.get_by_test_id("auto-model-label")
        await page.wait_for_function(
            "() => { const e = document.querySelector('[data-testid=auto-model-label]');"
            " return !!e && !(e.textContent || '').includes('Auto') }", timeout=10000)
        assert (await label.first.inner_text()).strip() == "GPT Image 2.6 Flare"
        # evidence: menu still shows Auto off + the same Flare checked
        await modelbutton.click()
        await menu.wait_for()
        assert await menu.locator('[role=switch]').get_attribute("aria-checked") != "true"
        assert await menu.locator('button[title="' + FLARE + '"]').get_attribute("data-on") is not None
        await page.screenshot(path=str(SHOT / f"studio-same-manual-selected-{lang}.png"))
        await page.keyboard.press("Escape")
        # 4) generate: the submitted model must stay Flare …
        await page.locator(".ca-gen__send").click()
        for _ in range(120):
            if mock_ws["submits"]:
                break
            b = page.locator(".ca-modal .ca-panel__primary")
            if await b.count() and await b.first.is_visible():
                await b.first.click()
            await page.wait_for_timeout(150)
        await page.wait_for_timeout(1000)
        # … and the result source must be the manual pick too (no Auto · label / no reason tip)
        target = page.get_by_test_id("auto-model-label")
        await page.wait_for_function(
            "() => { const e = document.querySelector('[data-testid=auto-model-label]');"
            " return !!e && !(e.textContent || '').includes('Auto') }", timeout=20000)
        assert (await target.first.inner_text()).strip() == "GPT Image 2.6 Flare"
        # manual source: no Auto hover reason is attached to the label (Auto cards set aria-label)
        assert await target.first.get_attribute("aria-label") is None
        assert await page.locator(".ca-tip").count() == 0
        await page.screenshot(path=str(SHOT / f"studio-same-submitted-{lang}.png"))
        await browser.close()
        assert len(mock_ws["submits"]) == 1, mock_ws["submits"]
        assert mock_ws["submits"][0][0] == FLARE
        choice = manual[-1]["response"].get("model_choice") or {}
        assert choice.get("auto") is False
        assert choice.get("model") == FLARE


async def test_studio_auto_estimate_then_reference_does_not_use_a_stale_t2i_record(app_url, mock_ws):
    """#953: an Auto T2I record cached by the estimate must not become the model of an edit job.

    Studio Auto estimate (Flare T2I) → add a reference (the card now runs image_edit) → Generate.
    The old branch attached the T2I record to the edit node, so estimate/submit asked
    image_edit for a text-to-image id (400). The model and its source must follow the card.
    """
    SHOT.mkdir(parents=True, exist_ok=True)
    mock_ws["png"] = _label_png(SHOT / "studio-ref-mock.png", 1024, 1024, (32, 96, 64), "MOCK #953 reference")
    ref = SHOT / "upload-subject-953.png"
    _label_png(ref, 768, 768, (120, 64, 32), "MOCK #953 reference input")
    estimates: list[dict] = []
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        page = await browser.new_page(viewport={"width": 1600, "height": 1000})
        await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.e2e','1')")

        async def watch_estimate(route):
            response = await route.fetch()
            try:
                body = await response.json()
            except Exception:
                body = {}
            estimates.append({"status": response.status, "request": route.request.post_data_json, "response": body})
            await route.fulfill(response=response)

        await page.route("**/comfyart/wavespeed/estimate", watch_estimate)
        await page.goto(app_url)
        await page.wait_for_timeout(1500)
        for attempt in range(3):  # the app shell can be slow to paint under a loaded CI box
            await page.mouse.click(28, 83)
            try:
                await page.locator(".tl-canvas").wait_for(timeout=8000)
                break
            except Exception:
                if attempt == 2:
                    raise
                await page.wait_for_timeout(500)
        await page.wait_for_timeout(600)
        if await page.locator(".ca-modal").count():
            await page.keyboard.press("Escape")
        await page.locator(".ca-dock .ca-split .ca-bar__btn").first.click()
        await page.locator(".ca-gen__prompt").wait_for()
        await page.locator(".ca-gen__prompt").fill("a cup of coffee on a table")
        # Auto estimate for text_to_image is cached on the card
        await page.wait_for_function(
            "() => { const e = document.querySelector('[data-testid=auto-model-label]');"
            " return !!e && (e.textContent || '').includes('Auto') }", timeout=30000)
        # a reference switches the job to image_edit; the stale T2I record must not follow it
        await page.locator(".ca-gen input[type=file]").set_input_files(str(ref))
        await page.locator(".ca-gen__refs .ca-gen__ref").first.wait_for(timeout=15000)
        edit_estimates: list[dict] = []
        for _ in range(100):
            edit_estimates = [e for e in estimates
                              if ((e.get("request") or {}).get("inputs") or {}).get("feature") == "image_edit"]
            if edit_estimates:
                break
            await page.wait_for_timeout(100)
        assert edit_estimates, [e.get("request") for e in estimates]
        assert edit_estimates[-1]["status"] == 200, edit_estimates[-1]
        choice = (edit_estimates[-1].get("response") or {}).get("model_choice") or {}
        assert str(choice.get("model") or "").endswith("/edit"), choice
        assert choice.get("auto") is True, choice
        await page.locator(".ca-gen__send").click()
        for _ in range(120):
            if mock_ws["submits"]:
                break
            b = page.locator(".ca-modal .ca-panel__primary")
            if await b.count() and await b.first.is_visible():
                await b.first.click()
            await page.wait_for_timeout(150)
        await page.wait_for_timeout(1000)
        await page.screenshot(path=str(SHOT / "studio-ref-submitted.png"))
        await browser.close()
        assert len(mock_ws["submits"]) == 1, mock_ws["submits"]
        submitted = mock_ws["submits"][0][0]
        assert submitted.endswith("/edit"), submitted
        assert submitted == choice.get("model"), (submitted, choice)


CASES = {
    # before-after: a skill_size skill (extra coverage, not one of the four #953 sources)
    "auto": (
        {"prompt": "beauty before after card", "skill": "before-after", "width": 1920, "height": 1080,
         "ratio": "16:9", "model": QEDIT, "refs": ["loose:0"]},
        "帮我做个前后对比，暗疮和肉色不均",
    ),
    # user explicitly names the model
    "manual": (
        {"prompt": "a cup of coffee on a table", "model": FLARE},
        {"zh": "请用 GPT Image 2.6 Flare 做一张咖啡桌面图",
         "en": "Please use GPT Image 2.6 Flare for a cup of coffee"},
    ),
    # generic Auto: no skill, no model
    "generic-auto": (
        {"prompt": "a cup of coffee on a table"},
        {"zh": "做一张咖啡桌面图，模型你来定", "en": "Make a coffee table image, you pick the model"},
    ),
    # agent auto-fill: the tool call carries a model the user never named ("你来选")
    "agent-fill": (
        {"prompt": "a cup of coffee on a table", "model": FLARE},
        {"zh": "你来选一个模型，做一张咖啡桌面图",
         "en": "You pick a model and make a coffee table image"},
    ),
    # skill pin: pose-fission is pinned to Nano Banana Pro edit (2K, 3:4)
    "pose-fission": (
        {"prompt": "same person, same outfit, one new standing pose", "skill": "pose-fission",
         "refs": ["loose:0"]},
        {"zh": "帮我换一个姿势", "en": "Give me a new pose"},
    ),
}

AGENT_CASES = [("auto", "zh"), ("auto", "en"), ("manual", "zh"), ("manual", "en"),
               ("generic-auto", "zh"), ("generic-auto", "en"), ("agent-fill", "zh"), ("agent-fill", "en"),
               ("pose-fission", "zh"), ("pose-fission", "en")]


@pytest.mark.parametrize("case,lang", AGENT_CASES)
async def test_agent_quote_and_history_agree(app_url, mock_ws, monkeypatch, case, lang):
    """Quote copy, task-history pill, and the submitted model must agree."""
    from server import PromptServer
    from ComfyArt.api import mcp_commands

    SHOT.mkdir(parents=True, exist_ok=True)
    upload = SHOT / "upload-subject.png"
    _label_png(upload, 480, 640, (100, 50, 80), "MOCK #953 uploaded subject")
    dims = {"auto": (1920, 1080), "pose-fission": (1536, 2048)}.get(case, (1024, 1024))
    mock_ws["png"] = _label_png(SHOT / "mock-result.png", *dims, (32, 96, 64), "MOCK #953 (no paid call)")
    args, user = CASES[case]
    if isinstance(user, dict):
        user = user[lang]
    fake = ChoiceProvider(args, user)
    register_provider(fake)
    write_settings(**{"enable-mcp": True, "enable-bot": True, "bot-provider": fake.id, "bot-enable-review": False})
    sockets: list = []
    original = PromptServer.instance.send_sync

    def forward(event, data, sid=None):
        original(event, data, sid)
        for ws in list(sockets):
            try:
                ws.send(json.dumps({"type": event, "data": data}))
            except Exception:
                pass

    monkeypatch.setattr(PromptServer.instance, "send_sync", forward)
    relayed: list = []
    submit = canvas.submit_command

    async def capture(action, arguments, *a, **kw):
        if action == "generate_image":
            relayed.append(dict(arguments))
        return await submit(action, arguments, *a, **kw)

    monkeypatch.setattr(canvas, "submit_command", capture)
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        ctx = await browser.new_context(viewport={"width": 1600, "height": 1000})
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: sockets.append(ws))
        page = await ctx.new_page()
        await page.add_init_script(
            f"localStorage.setItem('comfyart.lang','{lang}'); localStorage.setItem('comfyart.e2e','1')"
        )
        await page.goto(app_url)
        await page.wait_for_timeout(800)
        if args.get("skill"):
            await page.get_by_test_id("rail-skills").click()
            card = page.locator('[data-testid="skills-wall-card"][data-skill="' + args["skill"] + '"]')
            await card.scroll_into_view_if_needed()
            await card.hover()
            await card.get_by_test_id("skills-card-try").click()
            dlg = page.get_by_test_id("skill-run-dialog")
            await dlg.locator("input[type=file]").first.set_input_files(str(upload))
            await page.wait_for_timeout(600)
            await dlg.get_by_test_id("skill-run-go").click()
        else:
            await page.mouse.click(28, 83)
            await page.locator(".tl-canvas").wait_for()
        await page.locator(".ca-composer__input").wait_for(timeout=30000)
        await page.wait_for_timeout(600)
        if await page.locator(".ca-modal").count():
            await page.keyboard.press("Escape")
        await page.locator(".ca-composer__input").fill(user)
        await page.locator(".ca-composer").get_by_text(fake.label, exact=True).wait_for(timeout=15000)
        for client in mcp_commands._pages:
            PromptServer.instance.sockets[client] = object()
        await page.locator("button[data-slot=send]").click()
        await page.locator("[data-testid=chat-inline-confirm-desc]").wait_for(timeout=20000)
        quote_max = page.locator(".ca-agent .ca-wide-only")
        if await quote_max.count() and await quote_max.first.is_visible():
            await quote_max.first.click()
            await page.wait_for_timeout(300)
        await page.screenshot(path=str(SHOT / f"{case}-{lang}-quote.png"))
        quote_text = (await page.locator("[data-testid=chat-inline-planquote]").inner_text()).strip()
        lines = [x.text for x in fake.quote.lines]
        blob = quote_text + "\n" + "\n".join(lines)
        if case == "auto":
            assert "你指定了这个模型" not in blob and "you named this model" not in blob.lower()
            assert any("Auto ·" in t for t in lines)
            assert any("before-after" in t or "Qwen" in t for t in lines)
        elif case == "manual":
            assert "你指定了这个模型" not in blob and "you named this model" not in blob.lower()
            assert all("Auto ·" not in t for t in lines)
        else:
            # Auto / agent-filled / skill-pinned: never wording the user's own pick, always Auto copy.
            assert "你指定了这个模型" not in blob and "you named this model" not in blob.lower()
            assert any("Auto ·" in t for t in lines)
            assert "text-to-image" not in blob  # endpoint slug is not a model name
            if case == "generic-auto":
                assert "通用生图" in blob or "general image" in blob
            elif case == "agent-fill":
                assert "自动选择" in blob or "Auto picked" in blob
            else:  # pose-fission: the skill pin wording, not a user pick
                assert "pose-fission" in blob and "Nano Banana Pro" in blob
        await page.locator(".ca-chat-confirm button").last.click()
        for _ in range(150):
            if fake.results and len(fake.results) > 1:
                break
            b = page.locator(".ca-modal .ca-panel__primary")
            if await b.count() and await b.first.is_visible():
                await b.first.click()
            await page.wait_for_timeout(150)
        await page.wait_for_function(
            "() => [...document.querySelectorAll('img.tl-image, .tl-image img')].some(e => e.naturalWidth > 0)"
        )
        await page.wait_for_timeout(400)
        target = page.get_by_test_id("auto-model-label")
        if await target.count():
            maximize = page.locator(".ca-agent .ca-wide-only")
            if await maximize.count() and await maximize.first.is_visible():
                await maximize.first.click()
                await page.wait_for_timeout(300)
            await target.first.hover()
            await page.wait_for_timeout(900)
            await page.screenshot(path=str(SHOT / f"{case}-{lang}-hover.png"))
            label = (await target.first.inner_text()).strip()
            tip = page.locator(".ca-tip")
            tip_text = (await tip.first.inner_text()).strip() if await tip.count() else ""
            if case == "auto":
                assert "Auto ·" in label
                assert "你指定了这个模型" not in tip_text and "you named this model" not in tip_text.lower()
                assert "before-after" in tip_text or "1920" in tip_text or "Qwen" in tip_text
            elif case == "manual":
                assert "Auto ·" not in label
                assert await tip.count() == 0
            else:
                # task-history pill + hover reason agree with the quote card (no user-named copy)
                assert "Auto ·" in label
                assert "你指定了这个模型" not in tip_text and "you named this model" not in tip_text.lower()
                assert "text-to-image" not in label
                if case == "generic-auto":
                    assert "通用生图" in tip_text or "general image" in tip_text
                elif case == "agent-fill":
                    assert "自动选择" in tip_text or "Auto picked" in tip_text
                else:  # pose-fission
                    assert "pose-fission" in tip_text and "Nano Banana Pro" in label
        assert len(mock_ws["submits"]) == 1, mock_ws["submits"]
        submitted = mock_ws["submits"][0][0]
        if case == "auto":
            assert submitted == QEDIT
            choice = (fake.results[0] or {}).get("model_choice") or {}
            assert choice.get("auto") is True
            assert "你指定了这个模型" not in str(choice.get("reason"))
        elif case == "manual":
            assert submitted == FLARE
        else:
            # display fix changes nothing about the route: one submit on the model the quote named
            expected = "google/nano-banana-pro/edit" if case == "pose-fission" else FLARE
            assert submitted == expected
            choice = (fake.results[0] or {}).get("model_choice") or {}
            assert choice.get("auto") is True
            assert choice.get("model") == submitted
            assert "你指定了这个模型" not in str(choice.get("reason"))
        await browser.close()


async def test_vector_same_source_keeps_layout_and_lighting_separate(app_url, mock_ws):
    """The first copy stays intact and only the second copy becomes a lighting map."""
    import folder_paths

    model = "google/nano-banana-3/text-to-vector"
    src = "/api/view?filename=lantern.png&type=input"
    raw = _label_png(folder_paths.STATE["base"] / "input/lantern.png", 96, 96, (198, 68, 43), "LIGHT")
    mock_ws["capture_uploads"] = {}
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.e2e','1')")
            await page.goto(app_url + "?project=vector-roles&new=1")
            await page.wait_for_function("(id) => window.__comfyartE2E?.listed().includes(id)", arg=model)
            args = {"model": model, "prompt": "Paper lantern, vector mark", "refs": [src, src],
                    "ref_modes": ["composition", "brightness"]}
            async with page.expect_request("**/comfyart/wavespeed/run") as pending:
                result = await page.evaluate("args => window.__comfyartE2E.command('generate_image', args)", args)
                assert result["ok"], result
            job = (await pending.value).post_data_json["inputs"]
            [(endpoint, payload)] = mock_ws["submits"]
            assert endpoint == model
            assert job.get("prep") == [None, "brightness"]
            assert "composition of image 1" in payload["prompt"]
            assert "brightness distribution of image 2" in payload["prompt"]
            first, second = [mock_ws["capture_uploads"][url.rsplit("/", 1)[-1]] for url in payload["images"]]
            assert first == raw
            with Image.open(io.BytesIO(second)) as guide:
                red, green, blue = guide.convert("RGB").split()
                assert red.tobytes() == green.tobytes() == blue.tobytes()
                low, high = red.getextrema()
                assert low < high
        finally:
            await browser.close()


@pytest.mark.parametrize(("main_model", "edit_model", "background"), [
    (GPT2, "google/nano-banana-3/edit", "transparent"),
    ("google/nano-banana-3/text-to-image", "openai/gpt-image-2/edit", "plain white"),
])
async def test_studio_edit_transparency_follows_the_submitted_model(app_url, mock_ws, main_model, edit_model, background):
    prompt = 'Keep the caption “Plain white background” verbatim. Refine the copper seal.'
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 960})
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            await page.goto(app_url + "?project=edit-transparency&new=1")
            await page.locator(".tl-canvas").wait_for()
            await page.keyboard.press("Escape")
            await page.locator(".ca-dock .ca-split .ca-bar__btn").first.click()
            await page.locator(".ca-gen__prompt").fill(prompt)
            model = page.locator(".ca-gen__foot [data-pill=model]")
            menu = page.get_by_test_id("model-menu")
            edit_tab = menu.get_by_role("button", name="Image edit", exact=True)
            edit = menu.locator(f'button[title="{edit_model}"]')
            await model.click()
            auto = menu.get_by_role("switch")
            if await auto.get_attribute("aria-checked") == "true":
                await auto.click()
            await menu.locator(f'button[title="{main_model}"]').click()
            await model.click()
            await edit_tab.click()
            await edit.click()
            await page.keyboard.press("Escape")
            await page.locator(".ca-gen input[type=file]").set_input_files(str(SHOT / "mock-result.png"))
            await pw.expect(page.locator(".ca-gen__ref")).to_be_visible()
            settings = page.locator(".ca-gen__foot [data-pill=settings]")
            await settings.click()
            await page.get_by_role("checkbox", name="Transparent background").check()
            await settings.click()
            await page.locator(".ca-gen__send").click()
            await page.locator(".ca-toolbar--image [title=More]").click()
            await page.get_by_role("button", name="Remix", exact=True).click()
            await model.click()
            await edit_tab.click()
            [(submitted, payload)] = mock_ws["submits"]
            assert submitted == edit_model and len(payload["images"]) == 1
            assert payload["output_format"] == "png"
            assert payload.get("background") == ("transparent" if background == "transparent" else None)
            assert payload["prompt"] == f"{prompt}, isolated subject on a {background} background"
            await pw.expect(edit).to_have_attribute("data-on", "true")
        finally:
            await browser.close()


async def test_agent_edit_format_survives_regeneration(app_url, mock_ws):
    import folder_paths

    name = "seal.png"
    (folder_paths.STATE["base"] / "input" / name).write_bytes(mock_ws["png"])
    edit = "google/nano-banana-3/edit"
    args = {"prompt": "Keep the existing enamel finish.", "model": GPT2, "edit_model": edit,
            "base": f"/api/view?filename={name}&type=input", "output_format": "jpeg"}
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page(viewport={"width": 1600, "height": 1100})
            await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.e2e','1')")
            await page.goto(app_url + "?project=base-format&new=1")
            await page.wait_for_function("id => window.__comfyartE2E?.listed().includes(id)", arg=GPT2)
            result = await page.evaluate("a => window.__comfyartE2E.command('generate_image', a)", args)
            assert result["ok"], result
            await page.locator(".ca-toolbar--image [title=More]").press("Enter")
            async with page.expect_response("**/comfyart/wavespeed/run"):
                await page.get_by_role("button", name="Regenerate", exact=True).press("Enter")
            assert [(m, body.get("output_format")) for m, body in mock_ws["submits"]] == [(edit, "jpeg")] * 2
        finally:
            await browser.close()


@pytest.mark.parametrize("with_ref", [False, True], ids=["text-to-image", "edit"])
async def test_agent_nano_banana_3_transparent_background(app_url, mock_ws, with_ref):
    import folder_paths

    model = "google/nano-banana-3/text-to-image"
    prompt = "Render a copper enamel seal."
    args = {"prompt": prompt, "model": model, "background": "transparent"}
    expected_model = model
    if with_ref:
        name = "alpha-seal.png"
        (folder_paths.STATE["base"] / "input" / name).write_bytes(mock_ws["png"])
        args["refs"] = [f"/api/view?filename={name}&type=input"]
        expected_model = "google/nano-banana-3/edit"

    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.e2e','1')")
            await page.goto(app_url + "?project=agent-native-alpha&new=1")
            await page.locator(".tl-canvas").wait_for()
            await page.wait_for_function("model => window.__comfyartE2E?.listed().includes(model)", arg=model)
            result = await page.evaluate("args => window.__comfyartE2E.command('generate_image', args)", args)
            assert result["ok"], result
            [(submitted_model, payload)] = mock_ws["submits"]
            assert submitted_model == expected_model
            if with_ref:
                assert len(payload["images"]) == 1
            assert payload["output_format"] == "png"
            assert payload["background"] == "transparent"
            assert prompt in payload["prompt"]
            assert "white background" not in payload["prompt"].lower()
            assert "opaque background" not in payload["prompt"].lower()
        finally:
            await browser.close()
