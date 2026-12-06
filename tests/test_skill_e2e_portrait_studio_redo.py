"""portrait-studio e2e: the replies around the set and redoing ONE image (Lovart 7fc60c86 reply).

The real built app in headless Chromium, real ComfyArt routes, real MCP tool dispatch, real chat panel,
real page command handlers (generate_image / wait_generation place real images on the canvas). The agent
uses the real Local agent with scripted model responses. WaveSpeed is a local mock (GPT Image 2.6 Sunburst edit in its
catalog) that returns local PNG fixtures, so nothing is paid.

Turn 1: read the registered skill -> portrait_studio_plan -> its reply (locked / changed, lighting, optics, pose, 「现在开始生成」) ->
one generate_image per slot (3) -> wait_generation -> portrait_studio_done -> table + parameters + closing.
Each of the three reply parts shows exactly once in the chat; the en UI shows English only.
Turn 2: the user names one image (「半身那张脸不像」 / "The half-body one doesn't look like me") ->
portrait_studio_redo -> one-line native Start quote -> one Sunburst edit of the original uploaded photo.
The new half-body image lands next to the first half-body image. Text alone and a naturally selected
portrait both allow the redo. Cancel leaves the set unchanged, and an explicitly uploaded different
source stops before pricing or generation. An English landscape follow-up gets its own 4:3/2K quote
and uses the same original source for one adjacent output.

dist/ must be a local build of this tree (`npx vite build`, not committed); a missing or stale dist/ or a
missing Chromium is a hard failure, never a skip. PORTRAIT_E2E_SHOTS=/dir keeps the screenshots.
"""
from __future__ import annotations

import asyncio
from hashlib import sha256
import io
import json
import os
import re
from pathlib import Path
from urllib.parse import urljoin

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageDraw

from ComfyArt.api import wavespeed
from ComfyArt.api.providers import ensure_run_store
from test_e2e_comment_edit import app_url  # noqa: F401  (real routes; uses this module's mock_ws)
from test_a_class_fullapp_e2e_911 import (
    _all_ids, _attached, _bind_open_project, _calls, _last_tool_json, _reply, _wait, local_agent,
)
from test_skill_e2e_portrait_studio import _send, ws_forward  # noqa: F401
from test_wavespeed import MODELS

pw = pytest.importorskip("playwright.async_api")

ROOT = Path(__file__).resolve().parent.parent
SHOTS = os.environ.get("PORTRAIT_E2E_SHOTS")
FIXTURE = json.loads((ROOT / "tests/fixtures/wavespeed_catalog_subset.json").read_text(encoding="utf-8"))
SB_EDIT = "openai/gpt-image-2.6-sunburst/edit"
GAP = 40  # src/jobs.ts
FRAME_PADDING = 24  # the original portraits sit in a chat frame; final output clears that frame too
CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
USER_TEXT = {"zh": "帮我用这张照片做一组专业形象照。", "en": "Make a professional portrait set from my photo."}
REDO_TEXT = {"zh": "半身那张脸不像，重做一下", "en": "The half-body one doesn't look like me, redo it"}
REDO_SHOT = {"zh": "半身", "en": "half body"}
PLAN_ARGS = {
    "zh": {"shots": "A", "outfit": "A", "scene": "A",
           "locked": ["五官轮廓", "黑色中长微卷发", "暖调自然肤色", "纤细身材比例"],
           "outfit_desc": "白长袖打底 + 黑 V 领针织背心", "reference_background": "罗马柱建筑空间"},
    "en": {"shots": "A", "outfit": "A", "scene": "A",
           "locked": ["facial features", "black shoulder-length wavy hair", "warm natural skin tone", "slim build"],
           "outfit_desc": "white long-sleeve top, black V-neck knit vest", "reference_background": "a columned hall"},
}
MARKERS = {"zh": ("现在开始生成", "已完成：", "验收提示："), "en": ("Starting the", "are done:", "Check: ")}
SHOT_PROMPTS = ("Shot size: face close-up", "Shot size: half body", "Shot size: three-quarter body")


@pytest.fixture(autouse=True, scope="module")
def built_dist():
    index = ROOT / "dist" / "index.html"
    if not index.is_file():
        pytest.fail("dist/index.html is missing: run `npx vite build` (local build, not committed) before this e2e")
    bundle = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in (ROOT / "dist").rglob("*.js"))
    if "portrait_studio_redo" not in bundle:
        pytest.fail("dist/ is stale (no portrait_studio_redo label): run `npx vite build` (local, not committed)")


@pytest.fixture(autouse=True)
def no_paid_keys(monkeypatch):
    for key in ("DEEPSEEK_API_KEY", "REPLICATE_API_TOKEN"):
        monkeypatch.delenv(key, raising=False)


def _png(w, h, rgb, label):
    img = Image.new("RGB", (w, h), rgb)
    d = ImageDraw.Draw(img)
    d.rectangle([w // 2 - 120, h // 4, w // 2 + 120, h // 4 + 300], fill=(240, 220, 200))
    d.text((24, 24), f"LOCAL FIXTURE {label}", fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


COLORS = [(60, 90, 140), (90, 130, 90), (140, 90, 70), (120, 70, 140), (70, 120, 130)]


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    """Local WaveSpeed: Sunburst edit in the catalog; each submit returns its own labeled PNG."""
    monkeypatch.delenv("WAVESPEED_API_KEY", raising=False)
    state = {"submits": [], "quotes": [], "uploads": {}}
    for bucket in (wavespeed._quotes, wavespeed._map_cache, wavespeed._jobs, wavespeed._submits, wavespeed._uploaded):
        bucket.clear()
    have = {m.get("model_id") for m in MODELS}
    models = list(MODELS) + [FIXTURE[m] for m in (SB_EDIT,) if m not in have]
    app = web.Application(client_max_size=80 * 2**20)

    async def models_route(_r):
        return web.json_response({"code": 200, "data": models})

    async def price(r):
        body = await r.json()
        state["quotes"].append(body)
        amount = 0.03 if body.get("input", {}).get("aspect_ratio") == "4:3" else 0.02
        return web.json_response({"code": 200, "data": {"model_id": body.get("model_id"), "price": amount, "unit_price": amount, "currency": "USD"}})

    async def upload(r):
        multipart = await r.multipart()
        part = await multipart.next()
        assert part.name == "file"
        checksum = sha256(await part.read()).hexdigest()
        assert await multipart.next() is None
        url = str(r.url.with_path(f"/cdn/up{len(state['uploads']) + 1}.png").with_query(None))
        state["uploads"][url] = checksum
        return web.json_response({"code": 200, "data": {"download_url": url}})

    async def submit(r):
        state["submits"].append((r.match_info["model"], await r.json()))
        return web.json_response({"code": 200, "data": {"id": f"task{len(state['submits'])}", "status": "created"}})

    async def result(r):
        n = int(r.match_info["id"][4:])
        data = {"id": r.match_info["id"], "status": "completed", "error": "",
                "outputs": [str(r.url.with_path(f"/cdn/out{n}.png").with_query(None))]}
        return web.json_response({"code": 200, "data": data})

    async def cdn(r):
        n = int(r.match_info["n"])
        _, body = state["submits"][n - 1]
        size = (2048, 1536) if body.get("aspect_ratio") == "4:3" else (768, 1024)
        return web.Response(body=_png(*size, COLORS[(n - 1) % len(COLORS)], f"result #{n}"), content_type="image/png")

    async def balance(_r):
        return web.json_response({"code": 200, "data": {"balance": 10}})

    app.router.add_get("/api/v3/models", models_route)
    app.router.add_get("/api/v3/balance", balance)
    app.router.add_post("/api/v3/model/price", price)
    app.router.add_post("/api/v3/media/upload/binary", upload)
    app.router.add_get("/api/v3/predictions/{id}/result", result)
    app.router.add_post("/api/v3/{model:.+}", submit)
    app.router.add_get(r"/cdn/out{n:\d+}.png", cdn)
    server = TestServer(app)
    await server.start_server()
    monkeypatch.setenv("WAVESPEED_BASE_URL", str(server.make_url("")))
    monkeypatch.setenv("WAVESPEED_API_KEY", "mock-not-a-real-key")
    monkeypatch.setattr(wavespeed, "POLL_MIN", 0.0)
    wavespeed._catalog.update({"at": 0.0, "models": {}})
    yield state
    await server.close()


async def _page(p, app_url, lang):  # noqa: F811
    try:
        browser = await p.chromium.launch()
    except Exception as e:  # noqa: BLE001
        pytest.fail(f"chromium not available, this e2e must not skip: {e}")
    ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN" if lang == "zh" else "en-US")
    return browser, ctx


async def _images(pg):
    return await pg.evaluate(
        """() => {
          const ed = window.__caEditor
          return ed.getCurrentPageShapes().filter((s) => s.type === 'image').map((s) => {
            const b = ed.getShapePageBounds(s.id)
            return { id: s.id, src: ed.getAsset(s.props.assetId)?.props.src, x: b.x, y: b.y, w: b.w, h: b.h, maxX: b.maxX, maxY: b.maxY }
          })
        }""")


def _overlap(a, b):
    return a["x"] < b["maxX"] and b["x"] < a["maxX"] and a["y"] < b["maxY"] and b["y"] < a["maxY"]


async def _bot_text(pg):
    return "\n".join(await pg.locator(".ca-chat__bot").all_inner_texts())


async def _until(fn, secs=30):
    for _ in range(int(secs * 10)):
        if await fn():
            return
        await asyncio.sleep(0.1)
    raise AssertionError("timed out")


async def _shot(pg, name, fit=True):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        if fit:
            await pg.evaluate("() => { window.__caEditor.zoomToFit({ animation: { duration: 0 } }) }")
        await pg.wait_for_timeout(700)
        await pg.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


async def _answer_quote(pg, quote, rows, answer="start"):
    assert await quote.locator(".ca-keys__row:not(.ca-plan__head)").count() == rows
    button = "chat-inline-confirm-ok" if answer == "start" else "chat-inline-confirm-cancel"
    async with pg.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as answered:
        await quote.get_by_test_id(button).click()
    response = await answered.value
    assert response.status == 202 and response.request.post_data_json["selected"] == [answer]
    await quote.wait_for(state="hidden", timeout=15000)


def _assert_price_inputs(prices, ratio):
    for price in prices:
        inputs = price["input"]
        assert price["model_id"] == SB_EDIT and inputs["aspect_ratio"] == ratio, price
        assert inputs["resolution"].lower() == "2k" and len(inputs["images"]) == 1, price


@pytest.mark.parametrize(("lang", "case"), [
    ("zh", "text"), ("en", "auto_selected"), ("en", "conflicting_upload"), ("zh", "cancel"),
    ("en", "landscape"),
])
async def test_skill_e2e_portrait_studio_note_then_redo_one(
    app_url, mock_ws, local_agent, ws_forward, monkeypatch, lang, case, record_property,  # noqa: F811
):
    provider, model = local_agent
    # The shared fixture scripts the model; verified upload admission still needs the real run lease.
    monkeypatch.setattr(provider, "_run_store", ensure_run_store)
    reference = _png(768, 1024, (200, 180, 160), "reference person")
    reference_hash = sha256(reference).hexdigest()
    prompt = "A professional portrait preserving the reference outfit against a solid studio background."
    placed: list[str] = []
    observed = {"skill_pages": []}
    landscape = case == "landscape"

    def request(n, tool, args, text=""):
        response = _calls((tool, args))
        msg = response["choices"][0]["message"]
        msg["tool_calls"][0]["id"] = f"portrait-{lang}-{n}"
        msg["content"] = text
        return response

    def initial(messages, step):
        read = {"action": "read", "id": "portrait-studio"}
        if step == 0:
            return request("skill-start", "skill", read)
        pages = observed["skill_pages"]
        if not observed.get("skill_read_complete"):
            page = json.loads(messages[-1]["content"])
            assert page.get("id") == "portrait-studio", page
            pages.append(page.get("content") or page["instructions"])
            if page.get("has_more"):
                offset = page.get("next_offset")
                assert offset == sum(map(len, pages)), page
                return request(f"skill-{offset}", "skill", {**read, "offset": offset})
            instructions = "".join(pages)
            for tool in ("portrait_studio_plan", "portrait_studio_done", "portrait_studio_redo", "portrait_studio_followup"):
                assert f"call {tool} once" in instructions, instructions
            assert instructions.index("call portrait_studio_plan once") < instructions.index("then generate via quote_plan")
            assert "placed image shape ids in the original plan order" in instructions
            observed["skill_read_complete"] = True
        step -= len(pages)
        if step == 0:
            [ref] = set(a["id"] for a in _attached(messages))
            assert ref == observed["reference_id"]
            return request(step, "portrait_studio_plan", {**PLAN_ARGS[lang], "refs": [ref], "prompt": prompt})
        if step == 1:
            plan = _last_tool_json(messages, "slots")
            shots = [s["shot"] for s in plan["slots"]]
            assert shots == ["closeup", "half", "three_quarter"]
            observed["steps"] = [{"text": shot, "tool": "generate_image", "arguments": {
                "prompt": prompt, "skill": "portrait-studio", "refs": [observed["reference_id"]],
                "ref_modes": ["content"], "count": 1, "shot": shot,
            }} for shot in shots]
            return request(step, "quote_plan", {"steps": observed["steps"]}, plan["user_message"])
        if 2 <= step <= 4:
            return request(step, "generate_image", observed["steps"][step - 2]["arguments"])
        if step == 5:
            ids = _all_ids(messages)
            assert len(ids) == 3, messages[-1]
            return request(step, "wait_generation", {"ids": ids, "timeout_s": 60})
        if step == 6:
            results = _last_tool_json(messages, "results")["results"]
            assert any(name == "wait_generation" and args.get("_approved_receipt") for name, args in model["mcp"])
            assert all(r.get("placed") and [r["placed_output"]["shape_id"]] == r["shapes"] for r in results), results
            placed.extend(shape for r in results for shape in r["shapes"])
            assert len(placed) == 3
            if landscape:
                return request("swapped-order", "portrait_studio_done", {"images": [placed[1], placed[0], placed[2]]})
            return request(step, "portrait_studio_done", {"images": list(placed)})
        if step == 7 and landscape:
            refused = json.loads(messages[-1]["content"])
            assert refused["status"] == "failed" and "slot order" in refused["error"], refused
            assert refused["submitted"] is refused["charged"] is False, refused
            assert len(mock_ws["submits"]) == 3
            return request(step, "portrait_studio_done", {"images": list(placed)})
        summary = _last_tool_json(messages, "user_message")
        assert summary and summary.get("status") == "done", summary
        return _reply(summary["user_message"])

    def revise_one(messages, step):
        if step == 0:
            if landscape:
                return request("landscape", "portrait_studio_followup", {"kind": "landscape", "slot": 2})
            return request("redo", "portrait_studio_redo", {"shot": REDO_SHOT[lang], "fix": "match the reference face shape"})
        if step == 1:
            redo = json.loads(messages[-1]["content"])
            observed["redo"] = redo
            if not redo.get("ids"):
                return _reply(redo.get("error", ""))
            return request("redo-wait", "wait_generation", {"ids": redo["ids"], "timeout_s": 60}, redo["user_message"])
        return _reply("")

    async with pw.async_playwright() as p:
        browser, ctx = await _page(p, app_url, lang)
        await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: ws_forward.append(ws))
        pg = await ctx.new_page()
        await pg.add_init_script(f"localStorage.setItem('comfyart.lang','{lang}');localStorage.setItem('comfyart.theme','light')")
        await pg.goto(app_url + f"?project=ppr{lang}&new=1&skill=portrait-studio&mode=agent")
        await pg.get_by_test_id("composer-skill-chip").wait_for(timeout=15000)
        await pg.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=15000)
        await _bind_open_project(pg)
        await pg.locator('.ca-composer__foot input[type="file"]').set_input_files({
            "name": "ps-ref.png", "mimeType": "image/png", "buffer": reference,
        })
        await pg.locator(".ca-composer").get_by_test_id("user-ref-chip").wait_for(timeout=15000)
        [original] = await _images(pg)
        observed["reference_id"] = original["id"]
        original_response = await pg.request.get(urljoin(app_url, original["src"]))
        assert original_response.ok and await original_response.body() == reference

        model["respond"] = initial
        async with pg.expect_response(lambda response: response.request.method == "POST" and response.url.endswith("/send")) as sent:
            await _send(pg, USER_TEXT[lang])
        first_send = await sent.value
        assert first_send.ok and [r["id"] for r in first_send.request.post_data_json["refs"]] == [original["id"]]
        quote = pg.get_by_test_id("chat-inline-planquote")
        await quote.wait_for(timeout=15000)
        assert not mock_ws["submits"] and not mock_ws["uploads"]
        await _answer_quote(pg, quote, rows=3)
        try:
            await _until(lambda: _has(pg, MARKERS[lang][2]), 20)
        except AssertionError:
            raise AssertionError({"chat": await _bot_text(pg), "submits": len(mock_ws["submits"]), "model_calls": model["n"]}) from None
        await pg.wait_for_timeout(1500)  # turn end: self-check runs, nothing else may be appended
        text = await _bot_text(pg)
        for m in MARKERS[lang]:
            assert text.count(m) == 1, (m, text)
        assert text.index(MARKERS[lang][0]) < text.index(MARKERS[lang][1]) < text.index(MARKERS[lang][2])
        if lang == "en":
            assert not CJK.search(text), text
        for bad in ("ISO", "1/250", "Kodak", "Portra 4", "Negative", "负面", "$"):
            assert bad not in text, bad
        assert "85mm" in text and "f/2.8" in text and "3:4" in text
        submits = list(mock_ws["submits"])
        assert len(submits) == 3, submits
        for (provider_model, body), shot in zip(submits, SHOT_PROMPTS, strict=True):
            assert provider_model == SB_EDIT and shot in body["prompt"], (provider_model, body.get("prompt"))
            assert [mock_ws["uploads"][url] for url in body["images"]] == [reference_hash]
        assert len(placed) == 3, placed
        before = {i["id"]: i for i in await _images(pg)}
        assert set(placed) <= set(before) and original["id"] in before and len(before) == 4, before
        quotes_before = len(mock_ws["quotes"])
        uploads_before = mock_ws["uploads"].copy()
        await pg.locator(".ca-chat__bot p", has_text=MARKERS[lang][0]).first.scroll_into_view_if_needed()
        await pg.locator(".ca-chat__bot p").first.scroll_into_view_if_needed()
        if case in {"text", "auto_selected"}:
            await _shot(pg, f"plan-{lang}")
        tables = pg.locator(".ca-chat__bot table")
        assert await tables.count() == 1
        await tables.first.scroll_into_view_if_needed()
        if case in {"text", "auto_selected"}:
            await _shot(pg, f"note-{lang}")
        close = "也可以顺手换背景色（米白 / 深灰）或补一版横版构图" if lang == "zh" else "I can also swap the background color (ivory / dark gray) or add a landscape version"
        assert close in text
        await pg.evaluate(
            """(needle) => {
              const el = [...document.querySelectorAll('.ca-chat__bot')].reverse()
                .find((e) => (e.innerText || '').includes(needle));
              if (!el) return;
              let s = el.parentElement;
              while (s && s.scrollHeight <= s.clientHeight + 1) s = s.parentElement;
              const composer = document.querySelector('.ca-composer');
              const pad = composer ? composer.getBoundingClientRect().height + 24 : 96;
              if (!s) { el.scrollIntoView({ block: 'end' }); return; }
              const er = el.getBoundingClientRect();
              const sr = s.getBoundingClientRect();
              s.scrollTop += er.bottom - (sr.bottom - pad);
            }""",
            close,
        )
        if case in {"text", "auto_selected"}:
            await _shot(pg, f"close-{lang}")

        # The third placement is selected by the normal canvas command when the set finishes.
        chips = pg.locator(".ca-composer").get_by_test_id("user-ref-chip")
        await chips.wait_for(timeout=5000)
        selected = await pg.evaluate("() => window.__caEditor.getSelectedShapeIds()")
        assert selected == [placed[2]], selected
        redo_refs = selected
        if case != "auto_selected":
            await pg.evaluate("() => { window.__caEditor.selectNone() }")
            await chips.wait_for(state="hidden", timeout=5000)
            redo_refs = []
        if case == "conflicting_upload":
            foreign = _png(768, 1024, (170, 70, 50), "different source")
            await pg.locator('.ca-composer__foot input[type="file"]').set_input_files({
                "name": "different-source.png", "mimeType": "image/png", "buffer": foreign,
            })
            await chips.wait_for(timeout=15000)
            [foreign_image] = [i for i in await _images(pg) if i["id"] not in before]
            response = await pg.request.get(urljoin(app_url, foreign_image["src"]))
            assert response.ok and await response.body() == foreign
            redo_refs = [foreign_image["id"]]

        model["respond"] = revise_one
        model["n"] = 0
        model["result"] = None
        revision_text = "Add a landscape version of the half-body portrait." if landscape else REDO_TEXT[lang]
        async with pg.expect_response(lambda response: response.request.method == "POST" and response.url.endswith("/send")) as sent:
            await _send(pg, revision_text)
        redo_send = await sent.value
        assert redo_send.ok and [r["id"] for r in redo_send.request.post_data_json["refs"]] == redo_refs
        if case == "conflicting_upload":
            assert await _wait(lambda: "redo" in observed, timeout=15), await _bot_text(pg)
            redo = observed["redo"]
            assert redo.get("kind") == "approved_source_changed" and not redo.get("ids"), redo
            assert redo["submitted"] is redo["generation_succeeded"] is redo["charged"] is False, redo
            assert await quote.count() == 0
            assert len(mock_ws["quotes"]) == quotes_before and mock_ws["uploads"] == uploads_before
            assert mock_ws["submits"] == submits
            assert {i["id"] for i in await _images(pg)} == {*before, *redo_refs}
            await _shot(pg, f"redo-conflicting-{lang}")
            await browser.close()
            return

        await quote.wait_for(timeout=15000)
        assert mock_ws["submits"] == submits and mock_ws["uploads"] == uploads_before
        assert {i["id"] for i in await _images(pg)} == set(before)
        if case == "cancel":
            await _answer_quote(pg, quote, rows=1, answer="cancel")
            assert await _wait(lambda: model["result"] is not None, timeout=15), await _bot_text(pg)
            assert mock_ws["submits"] == submits and mock_ws["uploads"] == uploads_before
            assert await quote.count() == 0
            assert {i["id"]: i for i in await _images(pg)} == before
            await _shot(pg, f"redo-cancel-{lang}")
            await browser.close()
            return
        capture = "landscape" if landscape else "redo"
        if landscape:
            prices = mock_ws["quotes"][quotes_before:]
            assert prices
            _assert_price_inputs(prices, "4:3")
            price_cell = quote.locator(".ca-keys__row:not(.ca-plan__head) .ca-panel__val")
            assert await price_cell.inner_text() == "3 credits"
            record_property("free_price_probes_before_start", len(prices))
        await _shot(pg, f"{capture}-quote-{lang}", fit=False)
        assert "redo" not in observed and mock_ws["submits"] == submits and mock_ws["uploads"] == uploads_before
        await _answer_quote(pg, quote, rows=1)
        assert await _wait(lambda: "redo" in observed, timeout=15), await _bot_text(pg)
        redo = observed["redo"]
        assert redo.get("slot") == 2 and redo.get("near") == placed[1] and len(redo.get("ids") or []) == 1, redo
        if landscape:
            assert redo["kind"] == "landscape", redo
        await _until(lambda: _count_images(pg, 5), 20)
        await pg.wait_for_timeout(1500)
        assert len(mock_ws["submits"]) == 4 and mock_ws["submits"][:3] == submits, mock_ws["submits"]
        provider_model, body = mock_ws["submits"][-1]
        assert [mock_ws["uploads"][url] for url in body["images"]] == [reference_hash]
        assert provider_model == SB_EDIT and "Shot size: half body" in body["prompt"] and "85mm portrait lens at f/2.8" in body["prompt"]
        expected_ratio = "4:3" if landscape else "3:4"
        assert body["aspect_ratio"] == expected_ratio and body["resolution"].lower() == "2k", body
        if landscape:
            assert "Format: 4:3 landscape." in body["prompt"] and "Format: 3:4" not in body["prompt"], body
        assert "Shot size: face close-up" not in body["prompt"] and "Shot size: three-quarter" not in body["prompt"]
        prices = mock_ws["quotes"][quotes_before:]
        _assert_price_inputs(prices, expected_ratio)
        if landscape:
            record_property("free_price_probes_total", len(prices))
        assert await quote.count() == 0
        after = {i["id"]: i for i in await _images(pg)}
        for sid, img in before.items():  # originals untouched: same ids, same files, same place
            assert sid in after and after[sid]["src"] == img["src"], sid
            assert after[sid]["x"] == pytest.approx(img["x"], abs=0.5) and after[sid]["y"] == pytest.approx(img["y"], abs=0.5), sid
        new = [after[s] for s in after if s not in before]
        assert len(new) == 1, new
        orig, revised = before[placed[1]], new[0]
        if landscape:
            assert revised["w"] / revised["h"] == pytest.approx(4 / 3), revised
        horizontal_gap = max(revised["x"] - orig["maxX"], orig["x"] - revised["maxX"])
        vertical_gap = max(revised["y"] - orig["maxY"], orig["y"] - revised["maxY"])
        aligned_gaps = [gap for gap, delta in (
            (horizontal_gap, revised["y"] - orig["y"]), (vertical_gap, revised["x"] - orig["x"]),
        ) if abs(delta) <= 0.5]
        assert any(GAP - 0.5 <= gap <= GAP + FRAME_PADDING + 0.5 for gap in aligned_gaps), (revised, orig)
        for sid, img in before.items():
            assert not _overlap(new[0], img), (sid, new[0], img)
        text = await _bot_text(pg)
        msg = redo["user_message"]
        assert msg in text and "2" in msg
        assert bool(CJK.search(msg)) is (lang == "zh")
        if lang == "en":
            assert not CJK.search(text), text
        for m in MARKERS[lang]:  # the set's replies are not repeated by the redo
            assert text.count(m) == 1, (m, text)
        # A successful redo placement must not trip the goal self-check (zh or en).
        assert "目标核对未通过" not in text and "Goal check failed" not in text, text
        # Scroll the redo reply into view (the English shot used to stop on the done summary).
        await pg.locator(".ca-chat__bot", has_text=msg).last.scroll_into_view_if_needed()
        await _shot(pg, f"{capture}-{lang}")
        await browser.close()


async def _has(pg, needle):
    return needle in await _bot_text(pg)


async def _count_images(pg, n):
    return len(await _images(pg)) >= n
