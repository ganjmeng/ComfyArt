"""Actual local browser/Agent replay with archived Lovart output bytes over loopback."""
from hashlib import sha256
import json
import os
from pathlib import Path
from struct import unpack_from
import re
from urllib.parse import urljoin, urlsplit

from aiohttp import web
from playwright.async_api import async_playwright
import pytest

from test_a_class_fullapp_e2e_911 import (
    _bind_open_project, _calls, _cancel_asks, _canvas_images, _last_tool_json, _reply, local_agent, ws_forward,
)
from test_e2e_comment_edit import app_url
import test_e2e_comment_edit as host

ROOT = Path(os.environ["META_ASSETS"])
OUT = Path(os.environ["META_EVIDENCE"])
RECEIPT = json.loads((ROOT / "qa/1058-meta-ads-originals/receipt.json").read_text())
BRIEF = RECEIPT["frozen_brief"]
SKILL = RECEIPT["skill"]
def remove_provenance_chunk(png):
    signature = b"\x89PNG\r\n\x1a\n"
    assert png.startswith(signature)
    chunks = [signature]
    position = len(signature)
    while position < len(png):
        length, kind = unpack_from(">I4s", png, position)
        end = position + length + 12
        if kind != b"caBX":
            chunks.append(png[position:end])
        position = end
    assert position == len(png)
    return b"".join(chunks)


ANCHOR_ORIGINAL = Path(os.environ["META_ANCHOR"]).read_bytes()
BOARD_ORIGINAL = (ROOT / "911/lovart-ai/20261202-meta-ads/stage1-raw-2.png").read_bytes()
USE_ORIGINAL = os.environ.get("META_ORIGINAL", "0") == "1"
ANCHOR, BOARD = ((ANCHOR_ORIGINAL, BOARD_ORIGINAL) if USE_ORIGINAL else
                 tuple(map(remove_provenance_chunk, (ANCHOR_ORIGINAL, BOARD_ORIGINAL))))
TEXT = "openai/gpt-image-2.6-flare/text-to-image"
EDIT = "openai/gpt-image-2.6-flare/edit"
STAGES = {
    1: "AEROBREW Mini 棚拍产品锚点，磨砂雾蓝不锈钢杯身及 USB-C 充电。",
    2: "AEROBREW Mini 横向三格方向板。方向为极简棚拍、理性证明、户外场景。",
    3: "AEROBREW Mini 理性证明方向 Meta Feed 主广告，限时立减 $20 · 30天无忧退换。",
}


def check_loopback(url):
    return url.startswith(("http://127.0.0.1:", "data:", "blob:"))


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    models = {model["model_id"]: model for model in host.MODELS}
    for key in TEXT, EDIT:
        models[key] = host.FIXTURE[key]
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    handle = web.Application._handle
    state = None
    approvals = []
    uploads = []
    answer_requests = []
    transport = []

    async def intercept(app, request):
        if request.method == "POST" and request.path.endswith("/answer"):
            answer = await request.json()
            safe = dict(answer)
            answer_requests.append(safe)
            if answer.get("selected") == ["start"]:
                approvals.append("start")
        if request.method == "POST" and request.path == "/api/v3/model/price" and os.environ.get("META_ASPECT_PRICE") == "1":
            body = await request.json()
            modeled_price = 0.17 if body["input"].get("aspect_ratio") == "9:16" else 0.09
            state["quotes"].append(body)
            state["price_receipts"].append({"aspect_ratio": body["input"].get("aspect_ratio"), "price_usd": modeled_price})
            return web.json_response({"code": 200, "data": {
                "model_id": body["model_id"], "price": modeled_price, "unit_price": modeled_price, "currency": "USD"}})
        if request.method == "POST" and request.path.startswith("/api/v3/") and request.path != "/api/v3/model/price":
            assert state is not None
            after_starts = len(approvals)
            before_submits = len(state["submits"])
            assert after_starts == before_submits + 1 and after_starts <= 2, request.path
            if request.path == "/api/v3/media/upload/binary":
                async for part in await request.multipart():
                    uploads.append(sha256(await part.read()).hexdigest())
                return web.json_response({"code": 200, "data": {"download_url": str(request.url.with_path("/cdn/up.png").with_query(None))}})
            assert request.path in {f"/api/v3/{TEXT}", f"/api/v3/{EDIT}"}
            transport.append((after_starts, request.path))
        if request.method == "GET" and request.path == "/cdn/out.png":
            assert state is not None
            stage = len(state["submits"])
            assert stage in {1, 2}
            return web.Response(body=(ANCHOR, BOARD)[stage - 1], content_type="image/png",
                                headers={"Cache-Control": "no-store"})
        return await handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", intercept)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state.update(approvals=approvals, uploads=uploads, answer_requests=answer_requests, transport=transport)
        state["price"].update({TEXT: 0.09, EDIT: 0.10})
        state["price_receipts"] = []
        yield state


def ask(prompt, options):
    return dict(prompt=prompt, options=[{"id": chr(65+i), "label": s} for i, s in enumerate(options)],
                min_selections=1, max_selections=1, allow_other=True)


def tool_steps(messages, key):
    row = _last_tool_json(messages, key)
    assert row, (key, "tool result missing")
    return row[key]


@pytest.mark.parametrize("intentional_board_leak", [False, True], ids=["stages", "planner-leak"])
async def test_meta_placement_native(app_url, mock_ws, local_agent, ws_forward, intentional_board_leak):
    provider, state = local_agent
    draft = {}
    placed = {}
    actual_tool_names = []
    browser_media = []
    submitted_ratios = {}
    selected_labels = []
    page_errors = []
    args_after_ask = {}
    expect_bound_leak = os.environ.get("META_EXPECT_BOUND_LEAK") == "1"
    stop_at_bad_quote = intentional_board_leak and not expect_bound_leak
    mode = "planner-leak" if intentional_board_leak else "stages"
    shots = OUT / mode
    shots.mkdir(parents=True, exist_ok=True)

    def scripts(messages, n):
        print("agent step", n, [str(m.get("content") or "")[:500] for m in messages[-3:] if m.get("role") == "tool"], flush=True)
        def args(stage, ratio, refs):
            return dict(skill=SKILL, stage=stage, ratio=ratio, count=1, prompt=STAGES[stage],
                        model=TEXT if stage == 1 else EDIT, refs=refs, ref_modes=["content"] * len(refs))

        def quoted(stage):
            item = draft[stage]
            return dict(steps=[{"tool": "generate_image", "text": STAGES[stage], "arguments": item}])

        def delivered():
            rows = tool_steps(messages, "results")
            ids = [sid for row in rows for sid in row.get("shapes", [])]
            assert len(ids) == 1, rows
            return ids[0]

        if n == 0:
            step = "skill", dict(action="read", name=SKILL)
        elif n == 1:
            step = "ask_user", ask("这套广告的投放版位？", ["4:5 · Feed", "9:16 · Story"])
        elif n == 2:
            assert _last_tool_json(messages, "selected")["selected"] == ["A"]
            step = "ask_user", ask("产品素材从哪里来？", ["先生成产品锚点", "上传产品照片"])
        elif n == 3:
            assert _last_tool_json(messages, "selected")["selected"] == ["A"]
            step = "ask_user", ask("先做哪种方向探索？", ["先看横向三方向板", "直接做主广告"])
        elif n == 4:
            assert _last_tool_json(messages, "selected")["selected"] == ["A"]
            draft[1] = args(1, "1:1", [])
            step = "quote_plan", quoted(1)
        elif n == 5:
            step = "generate_image", draft[1]
        elif n == 6:
            step = "wait_generation", dict(ids=tool_steps(messages, "ids"), timeout_s=18)
        elif n == 7:
            placed[1] = delivered()
            draft[2] = args(2, "4:5" if intentional_board_leak else "16:9", [placed[1]])
            args_after_ask["visible_turn_text_has_placement_label"] = "4:5 · Feed" in state["turn"].user_text
            step = "quote_plan", quoted(2)
        elif n == 8:
            if stop_at_bad_quote:
                return _reply("已取消本地候选方向板。")
            step = "generate_image", draft[2]
        elif n == 9:
            step = "wait_generation", dict(ids=tool_steps(messages, "ids"), timeout_s=18)
        elif n == 10:
            placed[2] = delivered()
            step = "ask_user", ask("请选择 Feed 主广告方向（本地回放）",
                                   ["01 极简棚拍", "02 理性证明", "03 户外场景"])
        elif n == 11:
            assert _last_tool_json(messages, "selected")["selected"] == ["B"]
            draft[3] = args(3, "1:1" if intentional_board_leak else "4:5", [placed[1], placed[2]])
            step = "quote_plan", quoted(3)
        else:
            assert n == 12, n
            return _reply("已取消本地终稿报价。")
        actual_tool_names.append(step[0])
        response = _calls(step)
        response["choices"][0]["message"]["tool_calls"][0]["id"] = f"meta-native-{n}"
        return response

    state["respond"] = scripts

    async def quote(pg, label, choice, before_submits):
        card = pg.get_by_test_id("chat-inline-planquote")
        try:
            await card.last.get_by_test_id("chat-inline-confirm-ok").wait_for(timeout=16000)
        except Exception:
            print("tool progress", actual_tool_names, "mcp", state["mcp"], "quotes", mock_ws["quotes"], "submits", len(mock_ws["submits"]), flush=True)
            print("chat", (await pg.locator("body").inner_text())[-5500:], "pageerrors", page_errors, flush=True)
            await pg.screenshot(path=shots / f"{label}-failure.jpg", type="jpeg", quality=82)
            _cancel_asks(state.get("chat") or "")
            raise
        assert len(mock_ws["submits"]) == before_submits
        current = card.last
        wire = mock_ws["quotes"][-1]
        inputs = wire["input"]
        submitted_ratios[label] = {
            "model": wire["model_id"], "ratio": inputs.get("aspect_ratio"),
            "size": inputs.get("size"), "resolution": inputs.get("resolution"),
            "reference_count": len(inputs.get("images") or []),
            "visible_card": (await current.inner_text()).strip(),
        }
        await pg.screenshot(path=shots / f"{label}-quote.jpg", type="jpeg", quality=85, animations="disabled")
        testid = "chat-inline-confirm-ok" if choice == "start" else "chat-inline-confirm-cancel"
        async with pg.expect_response(lambda resp: resp.request.method == "POST" and resp.url.endswith("/answer")) as response:
            await current.get_by_test_id(testid).click()
        result = await response.value
        assert result.status == 202
        assert result.request.post_data_json["selected"] == [choice]
        await current.get_by_test_id("chat-inline-confirm-ok").wait_for(state="hidden", timeout=15000)

    async def fit_visible_images(pg):
        await pg.evaluate("""async () => {
          const editor = window.__caEditor;
          const shapes = editor.getCurrentPageShapes().filter(s => s.type === 'image');
          await Promise.all(shapes.map(async shape => {
            const image = new Image();
            image.src = editor.getAsset(shape.props.assetId).props.src;
            await image.decode();
          }));
          editor.selectNone();
          editor.zoomToFit({animation: {duration: 0}});
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }""")

    async def answer(pg, text):
        dock = pg.get_by_test_id("question-dock")
        node = dock.locator(".ca-q__opt").filter(has_text=text)
        await node.wait_for(timeout=20000)
        await node.click()
        async with pg.expect_response(lambda resp: resp.request.method == "POST" and resp.url.endswith("/answer")) as response:
            await dock.locator(".ca-q__submit").click()
        assert (await response.value).status == 202
        selected_labels.append(text)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1480, "height": 920}, locale="zh-CN", service_workers="block")
        await context.route("**/*", lambda route: route.continue_() if check_loopback(route.request.url) else route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        page.on("pageerror", lambda error: page_errors.append(error.stack or str(error)))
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
        async with page.expect_response(lambda response: response.request.method == "POST" and response.url.endswith("/send")) as response:
            await composer.press("Enter")
        outbound = (await response.value).request.post_data_json
        assert outbound["text"] == BRIEF and not outbound.get("refs")
        await page.get_by_test_id("question-dock").get_by_text("4:5 · Feed").wait_for(timeout=15000)
        await page.wait_for_function("document.visibilityState === 'visible'")
        await page.screenshot(path=shots / "feed-choice.jpg", type="jpeg", quality=85)
        for label in ("4:5 · Feed", "先生成产品锚点", "先看横向三方向板"):
            await answer(page, label)
        await quote(page, "anchor", "start", 0)
        await quote(page, "board", "cancel" if stop_at_bad_quote else "start", 1)
        if not stop_at_bad_quote:
            dock = page.get_by_test_id("question-dock")
            await dock.get_by_text("02 理性证明").wait_for(timeout=25000)
            assert await dock.locator(".ca-q__opt[data-on]").count() == 0
            assert await dock.locator(".ca-q__submit").is_disabled()
            provider_reprice = os.environ.get("META_EXPECT_PROVIDER_REPRICE") == "1"
            expected_prices = ["1:1", "1:1", "16:9"] if provider_reprice else ["1:1", "16:9"]
            assert mock_ws["price_receipts"] == [
                {"aspect_ratio": aspect, "price_usd": 0.09} for aspect in expected_prices
            ]
            assert len(mock_ws["submits"]) == 2
            if provider_reprice:
                fresh_quote = mock_ws["quotes"][1]
                sent_model, sent_input = mock_ws["submits"][0]
                assert fresh_quote["model_id"] == sent_model == TEXT
                assert {k: sent_input[k] for k in ("aspect_ratio", "resolution")} == {
                    k: fresh_quote["input"][k] for k in ("aspect_ratio", "resolution")
                }
                assert not fresh_quote["input"].get("images") and not sent_input.get("images")
            await fit_visible_images(page)
            await page.screenshot(path=shots / "staged-board-and-review.jpg", type="jpeg", quality=87, animations="disabled")
            await answer(page, "02 理性证明")
            await quote(page, "feed-final", "cancel", 2)
        shapes = await _canvas_images(state["chat"])
        physical = sorted(shape["pixels"] for shape in shapes)
        assert physical == (["2048x2048"] if stop_at_bad_quote else ["2048x1152", "2048x2048"])
        for shape in shapes:
            url = shape.get("url") or shape.get("src")
            assert url and check_loopback(urljoin(app_url, url))
            download = await page.request.get(urljoin(app_url, url))
            assert download.ok
            browser_media.append({"physical": shape["pixels"], "sha256": sha256(await download.body()).hexdigest()})
        await browser.close()

    assert len(mock_ws["submits"]) == (1 if stop_at_bad_quote else 2)
    assert submitted_ratios["anchor"]["ratio"] == "1:1"
    assert submitted_ratios["anchor"]["reference_count"] == 0
    assert submitted_ratios["board"]["ratio"] == ("4:5" if stop_at_bad_quote else "16:9")
    assert submitted_ratios["board"]["reference_count"] == 1
    hashes = {sha256(ANCHOR).hexdigest()} if stop_at_bad_quote else {sha256(ANCHOR).hexdigest(), sha256(BOARD).hexdigest()}
    assert {row["sha256"] for row in browser_media} == hashes
    if not stop_at_bad_quote:
        assert mock_ws["uploads"] == [sha256(ANCHOR).hexdigest()]
        assert submitted_ratios["feed-final"]["ratio"] == "4:5"
        assert submitted_ratios["feed-final"]["reference_count"] == 2
        assert mock_ws["price_receipts"] == [
            {"aspect_ratio": aspect, "price_usd": 0.09} for aspect in [*expected_prices, "4:5"]
        ]
        assert len(mock_ws["approvals"]) == 2
        assert mock_ws["answer_requests"][-1]["selected"] == ["cancel"]
    (shots/"receipt.json").write_text(json.dumps({
        "product_head": os.environ["META_HEAD"],
        "product_pins": (OUT / "product.pins").read_text().splitlines(),
        "scope": "Scripted planner, actual product Agent/ask/quote/placement/Chromium, loopback transport",
        "fixture_media_is_unmodified_original": USE_ORIGINAL,
        "fixture_media_transform": None if USE_ORIGINAL else "Remove only PNG caBX provenance chunk from copies. IHDR, IDAT, and IEND bytes unchanged.",
        "source_hashes": [sha256(data).hexdigest() for data in (ANCHOR_ORIGINAL, BOARD_ORIGINAL)],
        "fixture_hashes": [sha256(data).hexdigest() for data in (ANCHOR, BOARD)],
        "page_errors": page_errors,
        "planner_profile": mode,
        "planner_ratios": {stage: value["ratio"] for stage, value in draft.items()},
        "planner_leak_expected_bound": expect_bound_leak,
        "original_frozen_brief": BRIEF,
        "native_answer_requests": mock_ws["answer_requests"],
        "selected_labels": selected_labels,
        "live_supplier_calls": 0, "external_usd": 0,
        "local_provider_submits": [{"model": model, "input": {key: value for key, value in arguments.items()
                                    if key in {"aspect_ratio", "resolution", "size"}}}
                                   for model, arguments in mock_ws["submits"]],
        "local_uploaded_hashes": mock_ws["uploads"],
        "provider_price_receipts": mock_ws["price_receipts"],
        "visible_quote_and_wire": submitted_ratios,
        "canvas_original_downloads": browser_media,
        "agent_tools": actual_tool_names,
        "planner_tool_placed_stage_ids": placed,
        "diagnostics": args_after_ask,
    }, ensure_ascii=False, indent=2) + "\n")
