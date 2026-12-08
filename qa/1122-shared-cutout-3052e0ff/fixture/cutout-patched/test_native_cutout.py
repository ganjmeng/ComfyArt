"""Native #32 anchor only. All planner/supplier effects use closed loopback fixtures."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import aiohttp
from aiohttp import web
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright, expect
import pytest

from inspect_anchor import inspect_media

from ComfyArt.api import providers
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from server import PromptServer
from test_a_class_fullapp_e2e_911 import (
    _bind_open_project, _calls, _cancel_asks, _last_tool_json, _reply, _wait, local_agent, ws_forward,
)
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text


CASE = json.loads(Path(__file__).with_name("CASE.json").read_text())
ANCHOR = CASE["anchor"]
MODEL = ANCHOR["model"]
QWEN = "wavespeed-ai/qwen-image-2.0/text-to-image"
CUT = "wavespeed-ai/image-background-remover"
CUT_LABEL = "仅对已落板的角色底图去背景"
PRICE = 0.09
SKILL = "game-art"
PLAN = ["确认风格说明与角色底图", "核验透明锚点，必要时对同源底图去背景", "基于同一立绘制作开屏与横版横幅"]


@pytest.fixture
def variant(request):
    return request.param


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir, variant):
    # Marked geometry and transparency make it impossible to confuse this with a character generation.
    dims = ANCHOR["quote_dimensions"]
    opaque = True
    original = Image.new("RGB" if opaque else "RGBA", tuple(dims),
                         "#808080" if opaque else (0, 0, 0, 0))
    draw = ImageDraw.Draw(original)
    draw.rectangle((230, 415, 1114, 1610), fill="#c5b0e8")
    draw.ellipse((470, 735, 874, 1139), fill="#452867")
    draw.text((672, 1210), "SYNTHETIC FIXTURE / ANCHOR ONLY", anchor="mm", font_size=44, fill="#151320")
    raw = BytesIO()
    original.save(raw, format="PNG")
    opaque_data = raw.getvalue()
    original.putalpha(Image.new("L", tuple(dims)))
    alpha = original.getchannel("A")
    ImageDraw.Draw(alpha).rectangle((230, 415, 1114, 1610), fill=255)
    original.putalpha(alpha)
    cut = BytesIO()
    original.save(cut, format="PNG")
    monkeypatch.setattr(host, "RESULT", opaque_data)
    models = {row["model_id"]: row for row in host.MODELS}
    for model in (MODEL, QWEN, CUT):
        models[model] = host.FIXTURE[model]
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    async for effect in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        effect.update(source_sha256=sha256(opaque_data).hexdigest(), cut_data=cut.getvalue(), uploads=[],
                      price={MODEL: PRICE, QWEN: .03, CUT: .004})
        yield effect


@pytest.mark.parametrize(("variant", "decision"), [
    ("auto-exact-cutout", "start"), ("auto-exact-cutout", "cancel-cutout"),
], indirect=["variant"])
async def test_xingqiong_native_anchor(app_url, mock_ws, local_agent, ws_forward, monkeypatch, decision, variant):
    out = Path(os.environ["GAME_ANCHOR_EVIDENCE"]) / f"{variant}-{decision}"
    out.mkdir()
    pinned = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pinned == [CASE[key] for key in ("head", "tree", "dist")]
    limit = CASE["qa_provider_prompt_max_chars"]
    assert max(len(ANCHOR["prompt"]), len(ANCHOR["prompt"].encode())) <= limit
    provider, state = local_agent
    asked = CASE["questions"]
    answers = {item["id"]: {"selected": item["answer"]} for item in asked}
    width, height = ANCHOR["quote_dimensions"]
    blocked_variant = variant == "sunburst-blocked"
    anchor_args = {"skill": SKILL, "stage": 1, "ratio": ANCHOR["ratio"], "count": 1,
                   "width": width, "height": height, "output_format": "png", "prompt": ANCHOR["prompt"]}
    if blocked_variant:
        anchor_args["model"] = MODEL
    expected_model = MODEL if blocked_variant else QWEN
    script = []
    diagnostics = {"planner_tool_results": [], "quote_route": [], "quote_objects": [],
                   "price_input": [], "browser_run": [], "browser_blocked_origins": []}

    def plan_response(messages, phase):
        script.append(phase)
        if phase == 0:
            opts = [{"id": item["id"], "prompt": item["prompt"], "preselect": False, "allow_other": True,
                     "min_selections": 1, "max_selections": len(item["options"]) if item["id"] == "materials" else 1,
                     "options": [{"id": letter, "label": label} for letter, label in zip("ABCD", item["options"])]}
                    for item in asked]
            reply = _calls(("ask_user", {"questions": opts}))
            reply["choices"][0]["message"]["content"] = "先定风格说明，再做透明全身立绘，最后基于同一锚点制作开屏和横幅。"
            return reply
        if phase == 1:
            assert json.loads(messages[-1]["content"])["answers"] == answers
            reply = _calls(("update_plan", {"steps": [{"text": PLAN[0], "status": "active"},
                                                       {"text": PLAN[1], "status": "pending"},
                                                       {"text": PLAN[2], "status": "pending"}]}))
            reply["choices"][0]["message"]["content"] = "风格说明：星辉圣殿，白金装甲与银紫头发，深紫内衬和一把三尖护手长剑。"
            return reply
        if phase == 2:
            return _calls(("quote_plan", {"steps": [{"tool": "generate_image", "text": ANCHOR["label"],
                                                      "arguments": anchor_args}]}))
        assert decision != "cancel", "Cancel must stop before any generation request"
        if phase == 3:
            return _calls(("generate_image", anchor_args))
        if phase == 4:
            result = _last_tool_json(messages, "ids")
            if not result:
                assert blocked_variant
                diagnostics["planner_tool_results"].append(messages[-1]["content"])
                return _reply("锚点尚未提交。")
            assert result.get("submitted", True) and len(result["ids"]) == 1
            return _calls(("wait_generation", {"ids": result["ids"]}))
        if phase == 5:
            result = _last_tool_json(messages, "results")
            [placed] = result["results"]
            assert placed["placed"] and placed["generation_succeeded"] and len(placed["shapes"]) == 1
            state["placed"] = placed
            return _calls(("update_plan", {"steps": [{"text": PLAN[0], "status": "done"},
                                                       {"text": PLAN[1], "status": "active"},
                                                       {"text": PLAN[2], "status": "pending"}]}))
        if phase == 6:
            placed = state["placed"]
            return _calls(("quote_plan", {"steps": [{"tool": "remove_background", "text": CUT_LABEL,
                                                      "arguments": {"id": placed["shapes"][0]}}]}))
        assert decision != "cancel-cutout", "Cancel must stop before the shared remover"
        if phase == 7:
            return _calls(("remove_background", {"id": state["placed"]["shapes"][0]}))
        if phase == 8:
            result = _last_tool_json(messages, "ids")
            assert len(result["ids"]) == 1
            return _calls(("wait_generation", {"ids": result["ids"]}))
        if phase == 9:
            result = _last_tool_json(messages, "results")
            [state["cut_placed"]] = result["results"]
            assert state["cut_placed"]["placed"]
            return _calls(("update_plan", {"steps": [{"text": PLAN[0], "status": "done"},
                                                       {"text": PLAN[1], "status": "done"},
                                                       {"text": PLAN[2], "status": "pending"}]}))
        assert phase == 10
        return _reply("透明全身立绘锚点已放到画布。待检查后再进入开屏和横版横幅。")

    state["respond"] = plan_response
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    origin = urlsplit(app_url)
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)
    # Retain the real /comfyart/mcp HTTP, schemas, lease and browser relay.
    fake_planner = provider._request_json
    real_http = LocalLlmProvider._request_json.__get__(provider)
    actual_calls = Counter()
    confirms = []
    real_confirm = provider._confirm_plan
    real_price = LocalLlmProvider._price_one.__get__(provider)
    real_route = provider._quote_route
    real_quote_steps = provider._quote_steps
    if blocked_variant:
        # Read the actual site's default for this isolated HOME; the inherited fixture
        # uses a high positive test threshold for its positive controls.
        monkeypatch.setattr(provider, "_threshold", LocalLlmProvider._threshold.__get__(provider))
        assert provider._threshold() == 0.50

    async def quote_steps(*args, **kwargs):
        got = await real_quote_steps(*args, **kwargs)
        if got is not None:
            diagnostics["quote_objects"].append({
                "threshold_usd": provider._threshold(), "ask": got.ask,
                "units": got.units, "total_usd": got.total,
                "lines": [{"text": row.text, "price": row.price, "unpriced": row.unpriced,
                           "reason": row.reason, "units": row.units} for row in got.lines],
            })
        return got

    async def price(model, inputs):
        diagnostics["price_input"].append({"model": model, "inputs": inputs})
        return await real_price(model, inputs)

    def route(tool, args, position=0):
        resolved = real_route(tool, args, position)
        diagnostics["quote_route"].append({"tool": tool, "args": args, "resolved": resolved})
        return resolved

    async def confirm(spec, turn, handle, **kwargs):
        confirms.append(spec.copy())
        return await real_confirm(spec, turn, handle, **kwargs)

    async def route_request(session, method, url, **kwargs):
        uri = urlsplit(url)
        if uri.path != "/comfyart/mcp":
            return await fake_planner(session, method, url, **kwargs)
        assert uri.scheme == "http" and uri.hostname == "127.0.0.1" and uri.port == origin.port
        payload = kwargs["json_body"]
        reply = await real_http(session, method, url, **kwargs)
        if payload["method"] == "tools/call":
            actual_calls[payload["params"]["name"]] += 1
        return reply

    native_request = aiohttp.ClientSession._request

    async def fenced_request(session, method, url, *args, **kwargs):
        uri = urlsplit(str(url))
        assert uri.scheme == "http" and uri.hostname == "127.0.0.1", "Test permits only numeric loopback"
        if method.upper() == "POST" and uri.path.endswith("/media/upload/binary"):
            assert decision == "start" and len(confirms) == 2 and len(mock_ws["submits"]) == 1
            data = kwargs["data"]
            [upload] = [field[2] for field in data._fields if field[0].get("name") == "file"]
            checksum = sha256(upload).hexdigest()
            assert checksum == mock_ws["source_sha256"]
            mock_ws["uploads"].append(checksum)
        elif method.upper() == "POST" and uri.path.startswith("/api/v3/") and not uri.path.endswith("/model/price"):
            n = len(mock_ws["submits"])
            assert n < 2 and len(confirms) == n + 1
            if n == 0:
                assert uri.path == f"/api/v3/{expected_model}" and not mock_ws["uploads"]
            else:
                assert decision == "start" and uri.path == f"/api/v3/{CUT}" and len(mock_ws["uploads"]) == 1
        kwargs["allow_redirects"] = False
        if method.upper() == "GET" and uri.path == "/cdn/out.png" and len(mock_ws["submits"]) == 2:
            monkeypatch.setattr(host, "RESULT", mock_ws["cut_data"])
        return await native_request(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", fenced_request)
    monkeypatch.setattr(provider, "_request_json", route_request)
    monkeypatch.setattr(provider, "_mcp_call_tool", LocalLlmProvider._mcp_call_tool.__get__(provider))
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_quote_steps", quote_steps)
    monkeypatch.setattr(provider, "_quote_route", route)
    monkeypatch.setattr(provider, "_price_one", price)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=os.environ.get("GAME_CHROMIUM", "/usr/bin/chromium"))
        context = await browser.new_context(viewport={"width": 1440, "height": 930}, locale="zh-CN", service_workers="block")
        native_submits = []

        async def browser_route(route):
            req = route.request
            uri = urlsplit(req.url)
            if uri.scheme in ("http", "https") and uri.hostname not in ("127.0.0.1", "localhost"):
                diagnostics["browser_blocked_origins"].append(uri.hostname)
                await route.abort()
            elif req.method == "POST" and uri.path.endswith("/wavespeed/run"):
                native_submits.append(req.post_data_json)
                if decision == "cancel":
                    await route.abort()
                else:
                    await route.continue_()
            else:
                await route.continue_()

        await context.route("**/*", browser_route)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        async def receive(response):
            if response.request.method == "POST" and urlsplit(response.url).path.endswith("/wavespeed/run"):
                diagnostics["browser_run"].append({"payload": response.request.post_data_json, "status": response.status,
                                                   "result": await response.json()})

        page.on("response", receive)
        try:
            await page.goto(app_url + "?view=skills")
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await expect(page.get_by_test_id("composer-skill-chip")).to_be_visible(timeout=15000)
            assert not await page.get_by_test_id("skill-run-dialog").count()
            await _bind_open_project(page)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as request:
                await _send_text(page, CASE["brief"])
            sent = await request.value
            brief = sent.request.post_data_json
            assert sent.ok and brief["text"] == CASE["brief"] and not brief["refs"] and not brief.get("preset")
            question = page.locator('[data-testid="question-dock"] .ca-q')
            quote = page.get_by_test_id("chat-inline-planquote")
            await question.wait_for(timeout=17000)
            assert not await question.locator(".ca-q__opt[data-on], .ca-q__rec").count()
            await question.screenshot(path=out / "01-zero-preselect.png")
            for i, item in enumerate(asked):
                block = question.locator(".ca-q__block").filter(has_text=item["prompt"])
                if i and not await block.count():
                    await question.locator(".ca-q__submit").click(timeout=5000)
                await block.wait_for(timeout=5000)
                await block.evaluate('(node) => node.scrollIntoView({block:"nearest", behavior:"instant"})')
                assert await block.locator("input").count() == 1
                assert await block.locator("button.ca-q__opt").count() == len(item["options"])
                for letter in item["answer"]:
                    i = ord(letter) - ord("A")
                    option = block.locator("button.ca-q__opt").nth(i)
                    assert item["options"][i] in await option.inner_text()
                    await option.click(timeout=5000)
                assert await block.locator(".ca-q__opt[data-on] .ca-q__letter").all_inner_texts() == item["answer"]
            assert not mock_ws["quotes"] and not mock_ws["submits"] and not native_submits and not await quote.count()
            await question.get_by_test_id("question-body").evaluate("el => { el.scrollTop = el.scrollHeight; }")
            submit = question.locator(".ca-q__submit")
            await expect(submit).to_contain_text("提交", timeout=5000)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer"), timeout=8000) as posted:
                await submit.click()
            response = await posted.value
            assert response.status == 202 and response.request.post_data_json["answers"] == answers
            if not blocked_variant:
                await quote.wait_for(timeout=17000)
                [spec] = confirms
                [line] = spec["lines"]
                assert spec["kind"] == "plan_quote" and spec["price_state"] == "quote" and ANCHOR["label"] in line["text"]
                assert not mock_ws["submits"] and not native_submits
                await quote.screenshot(path=out / "02-exact-single-anchor-quote.png")
                button = "chat-inline-confirm-ok"
                async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as posted:
                    await quote.get_by_test_id(button).click()
                response = await posted.value
                assert response.status == 202 and response.request.post_data_json["selected"] == ["start"]
                await expect(quote).to_contain_text(CUT_LABEL, timeout=18000)
                assert len(mock_ws["submits"]) == 1 and not mock_ws["uploads"]
                assert len(confirms) == 2 and confirms[1]["kind"] == "plan_quote" and confirms[1]["price_state"] == "quote"
                await quote.screenshot(path=out / "03-standalone-cutout-quote.png")
                button = "chat-inline-confirm-cancel" if decision == "cancel-cutout" else "chat-inline-confirm-ok"
                async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as posted:
                    await quote.get_by_test_id(button).click()
                response = await posted.value
                assert response.status == 202 and response.request.post_data_json["selected"] == ["cancel" if decision == "cancel-cutout" else "start"]
            assert await _wait(lambda: state.get("result"), timeout=24)
            images = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
                const asset = window.__caEditor.getAsset(s.props.assetId);
                return {id:s.id,src:asset.props.src,pixels:[asset.props.w,asset.props.h]};
            })""")
            assert len(confirms) == 2 and not await quote.count()
            assert len(mock_ws["submits"]) == len(native_submits) == len(images) == (2 if decision == "start" else 1)
            assert len(mock_ws["uploads"]) == int(decision == "start")
            model, body = mock_ws["submits"][0]
            assert model == QWEN and body["size"] == f"{width}*{height}" and body["prompt"] == ANCHOR["prompt"]
            if decision == "start":
                cut_model, cut_body = mock_ws["submits"][1]
                assert cut_model == CUT and urlsplit(cut_body["image"]).path == "/cdn/up.png"
            assert [item["model_id"] for item in mock_ws["quotes"]] == [QWEN, CUT]
            assert mock_ws["quotes"][0]["input"] == {"size": f"{width}*{height}"}
            assert mock_ws["quotes"][1]["input"] == {}
            delivered = []
            source = state["placed"]["shapes"][0]
            cutout = (state.get("cut_placed") or {}).get("shapes", [None])[0]
            for image in images:
                media = await page.request.get(urljoin(app_url, image["src"]), max_redirects=0)
                assert media.ok
                landed = await media.body()
                result = inspect_media(BytesIO(landed), (width, height))
                is_cut = image["id"] == cutout
                assert (is_cut or image["id"] == source) and result["alpha_screen_pass"] is is_cut
                assert sha256(landed).hexdigest() == (sha256(mock_ws["cut_data"]).hexdigest() if is_cut else mock_ws["source_sha256"])
                delivered.append({**result, "shape": image["id"], "alpha_cutout": is_cut,
                                  "sha256": sha256(landed).hexdigest()})
            await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }")
            await page.screenshot(path=out / "04-delivered-assets.png")
            summary = {"pins": dict(zip(("head", "tree", "dist"), pinned, strict=True)), "mode": decision,
                       "variant": variant, "structured_refusal_verified": blocked_variant,
                       "brief": CASE["brief"], "answers": answers, "payable_asks": len(confirms),
                       "confirm_threshold_usd": provider._threshold(),
                       "quote_objects": diagnostics["quote_objects"],
                       "quote_model": None if blocked_variant else expected_model,
                       "mock_unit_price_usd": None if blocked_variant else PRICE,
                       "anchor_prompt_sha256": sha256(ANCHOR["prompt"].encode()).hexdigest(),
                       "anchor_prompt_chars": len(ANCHOR["prompt"]),
                       "anchor_prompt_utf8_bytes": len(ANCHOR["prompt"].encode()),
                       "raw_pricer_calls": len(diagnostics["price_input"]),
                       "price_requests": mock_ws["quotes"], "browser_run_requests": len(native_submits),
                       "supplier_mock_submits": len(mock_ws["submits"]), "uploads": len(mock_ws["uploads"]),
                       "public_mcp_calls": actual_calls, "synthetic_placement": delivered, "later_stage_quotes": 0,
                       "external_requests": 0, "new_cost_usd": 0}
            (out / "receipt.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
        finally:
            diagnostics.update(price_wire=mock_ws["quotes"], supplier_submits=mock_ws["submits"],
                               native_submit_route_count=len(native_submits), developer_decision=decision,
                               poll_media=bool(state.get("placed")), new_provider_cost_usd=0)
            (out / "local-trace.json").write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2, default=str) + "\n")
            _cancel_asks(state.get("chat") or "")
            await browser.close()
