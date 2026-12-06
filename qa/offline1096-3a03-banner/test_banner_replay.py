"""#1095 frozen banner workflow through real shared HTTP/MCP and Chromium."""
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
from case_fixture import BASELINE, BRIEF, DIRECTION_PROMPT, RESULT, SKILL, STAGE_TITLES, intake, scripted
from ComfyArt.api import bot_turns, chat_store, paid_guard
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from server import PromptServer

BOARD_PIXELS = (1366, 2048)
FINAL_PIXELS = (2048, 878)

PAID_ENDPOINT = re.compile(r"/(?:bot/(?:chats/[^/]+/)?send|asks/[^/]+/answer|wavespeed/run|mcp_command_result)$")
FIXTURE_PRICES = {
    "openai/gpt-image-2.6-flare/text-to-image": 0.04,
    "openai/gpt-image-2.6-flare/edit": 0.07,
    "openai/gpt-image-2.6-sunburst/edit": 0.07,
    "google/nano-banana-pro/text-to-image": 0.04,
    "google/nano-banana-pro/edit": 0.07,
}


def output_image(size, index):
    image = Image.new("RGB", size, (242, 242, 235))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=75)
    if index == 0:
        for i, color in enumerate(((39, 93, 118), (77, 123, 100), (86, 83, 112))):
            top = 152 + i * 620
            draw.rectangle((65, top, size[0] - 65, top + 525), fill=color)
            draw.text((size[0] // 2, top + 260), f"MOCK CONCEPT {chr(65 + i)}", font=font, fill="white", anchor="mm")
    else:
        draw.text((size[0] // 2, size[1] // 2), "MOCK FINAL 21:9", font=font, fill=(28, 44, 60), anchor="mm")
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()

@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    base_handle = web.Application._handle
    assets = [output_image(size, i) for i, size in enumerate((BOARD_PIXELS, FINAL_PIXELS))]
    asset_sha256 = [sha256(asset).hexdigest() for asset in assets]
    uploads, wire = {}, []
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({name: host.FIXTURE[name] for name in FIXTURE_PRICES})
    monkeypatch.setattr(host, "MODELS", list(models.values()))

    async def handle(app, request):
        path, method = request.path, request.method
        if path == "/api/v3/media/upload/binary" and method == "POST":
            async for part in await request.multipart():
                if part.name == "file":
                    data = bytes(await part.read())
                    uri = str(request.url.with_path(f"/cdn/fixture-upload-{len(uploads) + 1}.png").with_query(None))
                    uploads[uri] = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
                    wire.append({"event": "upload", "url": uri, **uploads[uri]})
                    return web.json_response({"code": 200, "data": {"download_url": uri}})
            raise web.HTTPBadRequest(text="expected upload")
        if path.startswith("/api/v3/predictions/") and path.endswith("/result"):
            task = path.split("/")[-2]
            index = int(task.removeprefix("task")) - 1
            assert index in (0, 1), task
            url = str(request.url.with_path(f"/cdn/mock-banner-{index}.png").with_query(None))
            wire.append({"event": "result", "task": task, "sha256": asset_sha256[index]})
            return web.json_response({"code": 200, "data": {"id": task, "status": "completed", "outputs": [url]}})
        if path.startswith("/cdn/mock-banner-"):
            index = int(Path(path).stem.removeprefix("mock-banner-"))
            return web.Response(body=assets[index], content_type="image/png")
        if method == "POST" and path.startswith("/api/v3/"):
            wire.append({"event": "quote" if path.endswith("/model/price") else "submit",
                         "path": path, "body": await request.json()})
        return await base_handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", handle)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"].update(FIXTURE_PRICES)
        state.update(uploads=uploads, wire=wire, fixture_sha256=asset_sha256)
        yield state


def quote_blocks(chat_id):
    return [block for msg in chat_store.list_messages(chat_id) for block in msg.get("blocks", [])
            if block.get("kind") == "plan_quote"]


async def snapshot(page):
    return await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
      const a = window.__caEditor.getAsset(s.props.assetId);
      return {shape:s.id, pixels:[a?.props.w,a?.props.h], src:a?.props.src};
    })""")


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


async def test_frozen_morning_isle(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ["BANNER_ARTIFACTS"])
    mode = os.environ.get("BANNER_MODE", "frozen")
    user_brief = BRIEF + (" 终稿成品请用 21:9。" if mode == "final-conflict" else "")
    specs, expected_answers = intake(typed=mode == "final-conflict")
    provider, state = local_agent
    state["respond"] = scripted(state, mode=mode)
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    origin = urlsplit(app_url)
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)
    real_request = LocalLlmProvider._request_json.__get__(provider)
    model_request = provider._request_json
    real_mcp = LocalLlmProvider._mcp_call_tool.__get__(provider)
    real_confirm = provider._confirm_plan
    original_broadcast = bot_turns.broadcast
    traffic, rpc_wire, calls, finished, confirms, starts = [], [], [], [], [], []
    evidence = {
        "baseline": BASELINE, "mode": mode, "external_cost_usd": 0,
        "fixture": "scripted LLM and synthetic local board and banner output",
        "pins": subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines(),
        "requested_count": paid_guard.requested_count(user_brief),
    }

    async def audit_request(session, method, url, **kwargs):
        target = urlsplit(url)
        if target.path != "/comfyart/mcp":
            return await model_request(session, method, url, **kwargs)
        assert target.hostname == "127.0.0.1" and target.port == origin.port
        result = await real_request(session, method, url, **kwargs)
        request = kwargs["json_body"]
        rpc_wire.append({"method": request["method"], "tool": request.get("params", {}).get("name"),
                         "is_error": (result.get("result") or {}).get("isError"), "rpc_error": result.get("error")})
        return result

    async def trace_mcp(session, endpoint, name, args):
        guard = paid_guard.TURNS.get(state["chat"])
        before = {"cap": guard.cap, "user_count": guard.user_count, "used": dict(guard.used)} if guard else None
        text, images = await real_mcp(session, endpoint, name, args)
        calls.append({"name": name, "args": args, "result": text, "guard_before": before, "posts": len(mock_ws["submits"])})
        return text, images

    async def trace_confirm(spec, turn, handle, **kwargs):
        row = {"spec": spec.copy(), "posts_at_open": len(mock_ws["submits"])}
        confirms.append(row)
        decision = await real_confirm(spec, turn, handle, **kwargs)
        row.update(result=decision, confirmation_id=spec.get("confirmation_id"))
        return decision

    def trace_finish(event, payload):
        if event == "turn_done":
            finished.append(dict(payload))
        return original_broadcast(event, payload)

    monkeypatch.setattr(provider, "_request_json", audit_request)
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(provider, "_mcp_call_tool", trace_mcp)
    monkeypatch.setattr(provider, "_confirm_plan", trace_confirm)
    monkeypatch.setattr(bot_turns, "broadcast", trace_finish)

    async def download(page, asset, size, expected_hash):
        response = await page.request.get(urljoin(app_url, asset["src"]))
        assert response.ok
        data = await response.body()
        with Image.open(io.BytesIO(data)) as image:
            assert tuple(asset["pixels"]) == image.size == size
        actual = sha256(data).hexdigest()
        assert actual == expected_hash
        return {"shape": asset["shape"], "url": asset["src"], "pixels": size, "sha256": actual}

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def record_response(response):
            path = urlsplit(response.url).path
            if response.request.method == "POST" and PAID_ENDPOINT.search(path):
                traffic.append({"path": path, "status": response.status, "body": response.request.post_data_json})

        page.on("response", record_response)
        question = page.locator('[data-testid="question-dock"] .ca-q')
        quote = page.get_by_test_id("chat-inline-planquote")

        async def start_stage(index):
            await quote.wait_for(timeout=18000)
            await quote.screenshot(path=str(out / f"02-quote-{index + 1}.png"))
            assert len(confirms) == index + 1 and confirms[index]["posts_at_open"] == index
            spec = confirms[index]["spec"]
            assert spec["kind"] == "plan_quote" and spec["price_state"] == "quote" and len(spec["lines"]) == 1
            assert STAGE_TITLES[index] in await quote.inner_text() and await quote.count() == 1
            assert not await question.count() and len(mock_ws["submits"]) == index
            assert not mock_ws["uploads"]
            expected_ratio = "2:3" if index == 0 else "21:9"
            price = mock_ws["quotes"][-1]["input"]
            evidence[f"stage_{index + 1}_quoted_ratio"] = price.get("aspect_ratio")
            assert price["aspect_ratio"] == expected_ratio and price["resolution"] == "2k", price
            if index == 1 and mode == "final-conflict":
                await page.screenshot(path=str(out / "02-final-before-start.png"))
            async with page.expect_response(
                lambda response: response.request.method == "POST" and "/asks/" in response.url and response.url.endswith("/answer")
            ) as posted:
                await quote.get_by_test_id("chat-inline-confirm-ok").click()
            clicked = await posted.value
            assert clicked.status == 202 and clicked.request.post_data_json["selected"] == ["start"]
            starts.append({"path": urlsplit(clicked.url).path, "status": clicked.status,
                           "body": clicked.request.post_data_json})

        try:
            await page.goto(app_url + "?view=skills")
            wall = page.get_by_test_id("skills-wall")
            await wall.wait_for(timeout=12000)
            tile = wall.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
            assert not await page.locator('[data-testid="skill-run-dialog"]').count()
            await _bind_open_project(page)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as posted:
                await _send_text(page, user_brief)
            sent = await posted.value
            request = sent.request.post_data_json
            assert sent.status == 200 and request["text"] == user_brief and request["refs"] == []
            assert request.get("skill") and not request.get("preset")
            evidence["exact_send"] = request
            await question.wait_for(timeout=18000)
            assert await question.count() == 1

            for i, spec in enumerate(specs, 1):
                block = question.locator(".ca-q__block").filter(has_text=spec["prompt"])
                if not await block.count():
                    await question.locator(".ca-q__submit").click()
                await block.wait_for(timeout=8000)
                await block.evaluate("(node) => node.scrollIntoView({block:'nearest',behavior:'instant'})")
                assert not await block.locator(".ca-q__opt[data-on], .ca-q__rec").count()
                assert await block.locator("button.ca-q__opt").count() == len(spec["options"])
                await question.screenshot(path=str(out / f"01-intake-{i}-{spec['id']}.png"))
                [letter] = expected_answers[spec["id"]]["selected"]
                choice = block.locator("button.ca-q__opt").nth(ord(letter) - ord("A"))
                assert spec["options"][ord(letter) - ord("A")]["label"] in await choice.inner_text()
                await choice.click()
                assert await block.locator(".ca-q__opt[data-on] .ca-q__letter").all_inner_texts() == [letter]
                assert not mock_ws["quotes"] and not mock_ws["submits"] and not await quote.count()
            await question.screenshot(path=str(out / "01-intake-selected.png"))
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as posted:
                await question.locator(".ca-q__submit").click()
            answered = await posted.value
            assert answered.status == 202 and answered.request.post_data_json["answers"] == expected_answers
            evidence["intake_answers"] = answered.request.post_data_json

            await start_stage(0)
            await question.wait_for(timeout=30000)
            assert await question.locator(".ca-q__prompt").all_inner_texts() == [DIRECTION_PROMPT]
            assert not await question.locator(".ca-q__opt[data-on], .ca-q__rec").count()
            assert await question.locator(".ca-q__submit").is_disabled()
            labels = await question.locator("button.ca-q__opt").all_inner_texts()
            assert len(labels) == 4
            [board] = await snapshot(page)
            assert board["shape"] == state["board"]["shape"] and board["src"] == state["board"]["src"]
            actual_board = await download(page, board, BOARD_PIXELS, mock_ws["fixture_sha256"][0])
            await render_canvas(page, [board])
            thumbs = question.get_by_test_id("ask-option-thumb")
            assert await thumbs.count() == 4
            await page.wait_for_function("""() => [...document.querySelectorAll('[data-testid="ask-option-thumb"]')]
               .every(img => img.complete && img.naturalWidth > 0)""", timeout=10000)
            images = await thumbs.evaluate_all("(els) => els.map(i => i.getAttribute('src'))")
            assert images == [board["src"]] * 4
            await page.screenshot(path=str(out / "03-board-direction-pending.png"))
            await question.screenshot(path=str(out / "03-direction-card.png"))
            await page.wait_for_timeout(1000)
            assert not finished and not await quote.count() and len(mock_ws["submits"]) == 1
            assert len(confirms) == 1 and state["n"] == 6
            assert confirms[0]["result"] == "start" and starts[0]["path"].endswith(f"/{confirms[0]['confirmation_id']}/answer")
            [model_quote] = [row for row in state["fixture_trace"] if row["tool"] == "quote_plan"]
            [model_generate] = [row for row in state["fixture_trace"] if row["tool"] == "generate_image"]
            assert model_quote["arguments"]["steps"][0]["arguments"]["stage"] == 1
            assert model_generate["arguments"]["stage"] == 1
            evidence["board_proposed_ratio"] = model_generate["arguments"]["ratio"]
            assert mock_ws["submits"][0][1]["aspect_ratio"] == "2:3"
            assert not mock_ws["submits"][0][1].get("images")
            evidence.update(board=actual_board, direction={"preselected": [], "labels": labels, "thumbnail_sources": images})

            if mode == "frozen":
                evidence.update(verified=True, stopped_at="direction", native_artifacts=[actual_board])
                return
            await question.locator("button.ca-q__opt").first.click()
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as posted:
                await question.locator(".ca-q__submit").click()
            direction_answer = await posted.value
            assert direction_answer.status == 202 and direction_answer.request.post_data_json["selected"] == ["A"]
            evidence["direction_answer"] = direction_answer.request.post_data_json
            await start_stage(1)
            if mode == "same-item":
                terminal = await _wait(lambda: finished[-1] if finished else None, timeout=16)
                assert terminal and terminal["status"] == "error"
                assert terminal["run"]["status"] == "paused"
                denied = [row for row in rpc_wire if row["tool"] == "generate_image" and row["is_error"]]
                assert len(denied) == 1, rpc_wire
                assert len(mock_ws["submits"]) == len(await snapshot(page)) == 1
                notice = page.get_by_text("已生成 1 张仍未完成，已停止", exact=False).first
                await notice.wait_for(timeout=7000)
                await page.screenshot(path=str(out / "04-same-item-stopped.png"))
                evidence.update(verified=True, stopped_at="same_item_cap", native_artifacts=[actual_board])
                return

            await page.get_by_text(RESULT, exact=True).wait_for(timeout=25000)
            terminal = await _wait(lambda: finished[-1] if finished else None, timeout=8)
            assert terminal and terminal["status"] == "done"
            shapes = await snapshot(page)
            assert [s["shape"] for s in shapes] == [state["board"]["shape"], state["final"]["shape"]]
            final = await download(page, shapes[1], FINAL_PIXELS, mock_ws["fixture_sha256"][1])
            await render_canvas(page, shapes)
            assert len(mock_ws["submits"]) == 2 and not await question.count() and not await quote.count()
            [(_, first_body), (model, final_body)] = mock_ws["submits"]
            assert first_body["aspect_ratio"] == "2:3" and model.endswith("/edit")
            assert final_body["aspect_ratio"] == "21:9" and final_body["resolution"] == "2k"
            [reference_url] = final_body["images"]
            assert mock_ws["uploads"][reference_url]["sha256"] == actual_board["sha256"]
            [first, second] = [row for row in calls if row["name"] == "generate_image"]
            assert not first["args"].get("refs") and second["args"]["refs"] == [board["shape"]]
            assert second["args"]["ref_modes"] == ["content"]
            assert (first["args"]["stage"], second["args"]["stage"]) == (1, 2)
            quote_proposals = [row["arguments"]["steps"][0]["arguments"] for row in state["fixture_trace"]
                               if row["tool"] == "quote_plan"]
            generate_proposals = [row["arguments"] for row in state["fixture_trace"] if row["tool"] == "generate_image"]
            assert [args["stage"] for args in quote_proposals] == [1, 2]
            assert [args["stage"] for args in generate_proposals] == [1, 2]
            proposal_ratio = "16:9" if mode == "final-conflict" else "21:9"
            assert [args["ratio"] for args in quote_proposals] == ["2:3", proposal_ratio]
            assert [args["ratio"] for args in generate_proposals] == ["2:3", proposal_ratio]
            assert (second["args"]["width"], second["args"]["height"], second["args"]["ratio"]) == (*FINAL_PIXELS, "21:9")
            browser_runs = [row for row in traffic if row["path"].endswith("/wavespeed/run")]
            assert len(browser_runs) == 2 and all(row["status"] == 200 for row in browser_runs)
            inputs = browser_runs[-1]["body"]["inputs"]
            assert (inputs["width"], inputs["height"]) == FINAL_PIXELS
            evidence.update(final_proposed_ratio=proposal_ratio,
                            final_approved_ratio=mock_ws["quotes"][-1]["input"]["aspect_ratio"],
                            final_submitted_ratio=final_body["aspect_ratio"])
            assert second["guard_before"] == {"cap": 1, "user_count": 1, "used": {STAGE_TITLES[0]: 1}}
            assert starts[1]["path"].endswith(f"/{confirms[1]['confirmation_id']}/answer")
            await page.screenshot(path=str(out / "04-synthetic-final.png"))
            evidence.update(verified=True, native_artifacts=[actual_board, final])
        finally:
            if not evidence.get("verified"):
                await page.screenshot(path=str(out / "diagnostic.png"), timeout=5000)
            evidence.update(browser_http=traffic, mcp=calls, provider=mock_ws, turn_done=finished,
                            model_fixture=state.get("fixture_trace"), confirmations=confirms, starts=starts,
                            raw_usage=store.list_usage_events(), mcp_http=rpc_wire)
            (out / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n")
            _cancel_asks(state.get("chat") or "")
            await browser.close()
