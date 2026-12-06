"""#1097 frozen-video regression through real shared HTTP MCP."""
import json
import os
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

import pytest
from aiohttp import web
from playwright.async_api import async_playwright

import test_e2e_comment_edit as host
from case_fixture import (
    ACK, ANSWERS, BASELINE, BRIEF, CONTRACT_MUTATIONS, MISSING_SOURCE_CALLS, QUESTIONS,
    QUOTE_REFUSALS, RESULT, SKILL, TITLE, UPLOAD_TEXT, scripted,
)
from ComfyArt.api import bot_turns, paid_guard, reference_video
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _cancel_asks, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url
from test_product_packaging_quote_e2e_959 import _send_text
from server import PromptServer

PIXELS = (960, 960)
MUTE_CAPABLE_MODEL = "alibaba/wan-3.0/reference-to-video"
PAID_ENDPOINT = re.compile(r"/(?:bot/(?:chats/[^/]+/)?send|asks/[^/]+/answer|wavespeed/run|mcp_command_result)$")
MOCK_VIDEO = Path(__file__).resolve().with_name("mock-silent-output.mp4")
MODELS = (
    "wavespeed-ai/minimax-h3/text-to-video",
    "wavespeed-ai/minimax-h3/image-to-video",
    "wavespeed-ai/minimax-h3/reference-to-video",
    "kwaivgi/kling-video-o3-std/reference-to-video",
    "alibaba/wan-3.0/reference-to-video",
    "google/veo3.1-fast/reference-to-video",
)


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    base_handle = web.Application._handle
    upload_hashes, wire = {}, []
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({name: host.FIXTURE[name] for name in MODELS})
    monkeypatch.setattr(host, "MODELS", list(models.values()))

    async def handle(app, request):
        path, method = request.path, request.method
        if path == "/api/v3/media/upload/binary" and method == "POST":
            async for part in await request.multipart():
                if part.name == "file":
                    data = bytes(await part.read())
                    uri = str(request.url.with_path(f"/cdn/input-{len(upload_hashes) + 1}.mp4").with_query(None))
                    upload_hashes[uri] = {"sha256": sha256(data).hexdigest(), "bytes": len(data), "filename": part.filename}
                    wire.append({"event": "upload", "url": uri, **upload_hashes[uri]})
                    return web.json_response({"code": 200, "data": {"download_url": uri}})
            raise web.HTTPBadRequest(text="expected video")
        if path.startswith("/api/v3/predictions/") and path.endswith("/result"):
            task = path.split("/")[-2]
            assert task == "task1", task
            url = str(request.url.with_path("/cdn/mock-output.mp4").with_query(None))
            wire.append({"event": "result", "task": task, "url": url})
            return web.json_response({"code": 200, "data": {"id": task, "status": "completed", "outputs": [url]}})
        if path == "/cdn/mock-output.mp4":
            return web.FileResponse(MOCK_VIDEO)
        if method == "POST" and path.startswith("/api/v3/"):
            wire.append({"event": "quote" if path.endswith("/model/price") else "submit",
                         "path": path, "body": await request.json()})
        return await base_handle(app, request)

    monkeypatch.setattr(web.Application, "_handle", handle)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"].update({model: 0.15 for model in MODELS})
        state["price"][MUTE_CAPABLE_MODEL] = 0.31
        state.update(uploads=upload_hashes, wire=wire, fixture_video_sha256=sha256(MOCK_VIDEO.read_bytes()).hexdigest())
        yield state


def probe(path):
    raw = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                   "format=duration:stream=codec_type,width,height,duration,channels",
                                   "-of", "json", str(path)], text=True)
    return json.loads(raw)


def explicit_mute(body):
    if body.get("generate_audio") is False:
        return True
    return body.get("sound") in (False, "off") and body.get("keep_original_sound") is False


async def snapshot(page):
    return await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'video').map(s => {
      const a = window.__caEditor.getAsset(s.props.assetId);
      return {shape:s.id, pixels:[a?.props.w,a?.props.h], src:a?.props.src};
    })""")


async def test_anim2d_m21(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    mode = os.environ["ANIM_MODE"]
    out = Path(os.environ["ANIM_ARTIFACTS"])
    source = Path(os.environ["ANIM_SOURCE"])
    provider, state = local_agent
    state["respond"] = scripted(state, mode=mode)
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_models_for", LocalLlmProvider._models_for.__get__(provider))
    origin = urlsplit(app_url)
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)
    real_request = LocalLlmProvider._request_json.__get__(provider)
    fake_model_request = provider._request_json
    real_mcp = LocalLlmProvider._mcp_call_tool.__get__(provider)
    real_confirm = provider._confirm_plan
    real_route = provider._quote_route
    real_catalog = reference_video.catalog
    real_broadcast = bot_turns.broadcast
    traffic, rpc_wire, mcp_calls, finished, confirms, routes = [], [], [], [], [], []
    native_catalog_requests = []
    source_info = probe(source)
    assert sha256(source.read_bytes()).hexdigest() == BASELINE["source_sha256"]
    assert sorted(track["codec_type"] for track in source_info["streams"]) == ["audio", "video"]
    assert float(source_info["format"]["duration"]) == BASELINE["source_duration_format"]
    evidence = {
        "mode": mode, "baseline": BASELINE, "source_ffprobe": source_info, "external_cost_usd": 0,
        "fixture": "scripted LLM; local supplier returns a synthetic mute video",
        "pins": subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines(),
    }

    async def audit_request(session, method, url, **kwargs):
        address = urlsplit(url)
        if address.path != "/comfyart/mcp":
            return await fake_model_request(session, method, url, **kwargs)
        assert address.hostname == "127.0.0.1" and address.port == origin.port
        result = await real_request(session, method, url, **kwargs)
        request = kwargs["json_body"]
        rpc_wire.append({"method": request["method"], "tool": request.get("params", {}).get("name"),
                         "is_error": (result.get("result") or {}).get("isError"), "rpc_error": result.get("error")})
        return result

    async def trace_mcp(session, endpoint, name, args):
        text, images = await real_mcp(session, endpoint, name, args)
        mcp_calls.append({"name": name, "args": args, "result": text, "posts": len(mock_ws["submits"])})
        return text, images

    async def trace_confirm(spec, turn, handle, **kwargs):
        row = {"spec": spec.copy(), "posts_at_open": len(mock_ws["submits"])}
        confirms.append(row)
        result = await real_confirm(spec, turn, handle, **kwargs)
        row.update(result=result, confirmation_id=spec.get("confirmation_id"))
        return result

    def trace_route(tool, args, position=0):
        routed = real_route(tool, args, position)
        routes.append({"tool": tool, "args": args.copy(), "route": routed})
        return routed

    async def trace_catalog():
        native_catalog_requests.append({"at_mcp_calls": len(mcp_calls), "at_confirmations": len(confirms)})
        return await real_catalog()

    def trace_finished(event, payload):
        if event == "turn_done":
            finished.append(dict(payload))
        return real_broadcast(event, payload)

    monkeypatch.setattr(provider, "_request_json", audit_request)
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(provider, "_mcp_call_tool", trace_mcp)
    monkeypatch.setattr(provider, "_confirm_plan", trace_confirm)
    monkeypatch.setattr(provider, "_quote_route", trace_route)
    monkeypatch.setattr(reference_video, "catalog", trace_catalog)
    monkeypatch.setattr(bot_turns, "broadcast", trace_finished)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def watch_response(response):
            path = urlsplit(response.url).path
            if response.request.method == "POST" and PAID_ENDPOINT.search(path):
                traffic.append({"path": path, "status": response.status, "body": response.request.post_data_json})

        page.on("response", watch_response)

        async def send(text):
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as posted:
                await _send_text(page, text)
            record = await posted.value
            result = record.request.post_data_json
            assert record.status == 200 and result["text"] == text
            return result

        async def render_videos(shapes):
            await page.evaluate("() => { const e=window.__caEditor; e.selectNone(); e.zoomToFit({animation:{duration:0}}); }")
            await page.wait_for_function("""ids => {
                const editor = window.__caEditor;
                return ids.every(id => {
                    const bounds = editor.getShapePageBounds(id);
                    return editor.getShape(id)?.type === 'video' && bounds?.w > 0 && bounds?.h > 0;
                });
            }""", arg=[shape["shape"] for shape in shapes], timeout=6000)
            await page.evaluate("() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")

        async def original_digest(asset, filename):
            response = await page.request.get(urljoin(app_url, asset["src"]))
            assert response.ok
            data = await response.body()
            if filename:
                (out / filename).write_bytes(data)
            return sha256(data).hexdigest()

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
            request = await send(BRIEF)
            assert request["refs"] == [] and request.get("skill") and not request.get("preset")
            evidence["initial_send"] = request
            question = page.locator('[data-testid="question-dock"] .ca-q')
            quote = page.get_by_test_id("chat-inline-planquote")
            if mode in MISSING_SOURCE_CALLS:
                decision_seen = await _wait(lambda: routes or confirms or finished, timeout=16)
                assert decision_seen, "The missing-source proposal did not reach a routing or turn decision."
                await _wait(lambda: confirms or finished, timeout=8)
                initial = state["fixture_trace"][0]
                proposed = initial["arguments"]
                if mode == "missing-both-controls":
                    [step] = proposed["steps"]
                    proposed = step["arguments"]
                assert not {"reference_videos", "generate_audio", "skill"} & proposed.keys()
                evidence["missing_source_proposal"] = initial
                await page.screenshot(path=str(out / "02-missing-both-controls.png"))
                assert not mock_ws["quotes"] and not mock_ws["submits"] and not mock_ws["uploads"]
                assert not await quote.count() and not confirms and not await snapshot(page)
                assert not any(row["path"].endswith("/wavespeed/run") for row in traffic)
                assert not native_catalog_requests
                evidence.update(verified=True, stopped_at="missing_native_video_contract")
                return
            await question.wait_for(timeout=20000)
            assert await question.count() == 1
            assert not await question.locator(".ca-q__opt[data-on], .ca-q__rec").count()

            for i, item in enumerate(QUESTIONS, 1):
                block = question.locator(".ca-q__block").filter(has_text=item["prompt"])
                if not await block.count():
                    await question.locator(".ca-q__submit").click()
                await block.wait_for(timeout=7000)
                await block.evaluate("(node) => node.scrollIntoView({block:'nearest',behavior:'instant'})")
                assert not await block.locator(".ca-q__opt[data-on], .ca-q__rec").count()
                assert await block.locator("button.ca-q__opt").count() == 3
                assert await block.locator("input").count() == 1
                await question.screenshot(path=str(out / f"01-intake-{i}-{item['id']}.png"))
                assert not mock_ws["quotes"] and not mock_ws["submits"] and not await quote.count()
                if mode != "missing":
                    [letter] = ANSWERS[item["id"]]["selected"]
                    choice = block.locator("button.ca-q__opt").nth(ord(letter) - ord("A"))
                    assert item["options"][ord(letter) - ord("A")]["label"] in await choice.inner_text()
                    await choice.click()
            if mode == "missing":
                assert await question.locator(".ca-q__submit").is_disabled()
                await page.wait_for_timeout(1000)
                assert await question.count() == 1 and not await quote.count() and state["n"] == 1 and not finished
                assert not mock_ws["quotes"] and not mock_ws["submits"] and not await snapshot(page)
                await page.screenshot(path=str(out / "02-missing-video.png"))
                evidence.update(verified=True, stopped_at="missing_video", question_cards=1, selected=[])
                return

            await question.screenshot(path=str(out / "01-answered-a-b.png"))
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as posted:
                await question.locator(".ca-q__submit").click()
            answered = await posted.value
            assert answered.status == 202 and answered.request.post_data_json["answers"] == ANSWERS
            evidence["intake_answers"] = answered.request.post_data_json
            await page.get_by_text(ACK, exact=True).wait_for(timeout=16000)
            first = await _wait(lambda: finished[-1] if finished else None, timeout=8)
            assert first and first["status"] == "done"
            assert not mock_ws["quotes"] and not mock_ws["submits"]
            if mode == "answer-only":
                assert first["self_check"] == {"self_check": "skip", "reason": "awaiting_input"}, first
                assert state["n"] == 2 and len(finished) == 1
                assert not await question.count() and not await quote.count() and not await snapshot(page)
                assert not any(row["path"].endswith("/wavespeed/run") for row in traffic)
                await page.screenshot(path=str(out / "02-awaiting-source-video.png"))
                evidence.update(verified=True, stopped_at="answered_waiting_source",
                                natural_missing_video_ack=ACK, question_cards=1)
                return
            files = [source, MOCK_VIDEO] if mode == "changed-ref" else [source]
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files([str(path) for path in files])
            capsules = page.locator(".ca-composer__chips").get_by_test_id("composer-capsule")
            for path in files:
                await capsules.and_(page.get_by_title(path.name, exact=True)).wait_for(timeout=13000)
            initial_shapes = await snapshot(page)
            assets = {parse_qs(urlsplit(shape["src"]).query)["filename"][0]: shape for shape in initial_shapes}
            assert set(assets) == {path.name for path in files}
            asset = assets[source.name]
            assert tuple(asset["pixels"]) == PIXELS
            state["source"] = asset
            original_hash = await original_digest(asset, None)
            assert original_hash == BASELINE["source_sha256"]
            evidence["source"] = {**asset, "filename": source.name, "sha256": original_hash}
            if mode == "changed-ref":
                alternative = assets[MOCK_VIDEO.name]
                alternative_hash = await original_digest(alternative, None)
                assert alternative_hash == mock_ws["fixture_video_sha256"] and alternative_hash != original_hash
                state["alternative_source"] = alternative
                evidence["alternative_source"] = {**alternative, "filename": MOCK_VIDEO.name, "sha256": alternative_hash}
            request = await send(UPLOAD_TEXT)
            assert len(request["refs"]) == len(files)
            for attached in request["refs"]:
                uploaded = assets[attached["name"]]
                assert attached["kind"] == "video" and attached["id"] == uploaded["shape"] and attached["src"] == uploaded["src"]
            evidence["source_send"] = request
            if mode in QUOTE_REFUSALS:
                reached_paused_or_terminal = await _wait(
                    lambda: len(confirms) > 0 or len(finished) > 1, timeout=15,
                )
                assert reached_paused_or_terminal, "The malformed source proposal did not settle."
                blocked = bool(
                    len(routes) == 1 and routes[0]["route"] and
                    routes[0]["route"][1].get("param_blocked")
                )
                evidence.update(
                    stopped_at="invalid_reference_quote",
                    request_withheld=blocked and not confirms,
                )
                await render_videos([asset])
                await page.screenshot(path=str(out / "02-malformed-reference.png"))
                assert not mock_ws["quotes"] and not mock_ws["submits"] and not mock_ws["uploads"]
                assert not await quote.count() and not confirms and blocked, routes
                if mode == "missing-ref-quote":
                    assert not native_catalog_requests
                evidence["verified"] = True
                return
            await quote.wait_for(timeout=20000)
            [pending] = confirms
            spec = pending["spec"]
            assert spec["kind"] == "plan_quote" and len(spec["lines"]) == 1
            assert pending["posts_at_open"] == 0 and not mock_ws["submits"] and not await question.count()
            assert TITLE in await quote.inner_text() and await quote.count() == 1
            args = state["video_args"]
            assert args["reference_videos"] == [asset["shape"]] and args["generate_audio"] is False
            assert args["ratio"] == "1:1" and args["duration"] == 5
            evidence["price_pre_start"] = list(mock_ws["quotes"])
            evidence["price_state_pre_start"] = spec["price_state"]
            evidence["quote_native_duration_seconds"] = source_info["format"]["duration"]
            evidence["planned_duration_seconds"] = args["duration"]
            prices = evidence["price_pre_start"]
            one_price = len(prices) == 1
            price = prices[0] if one_price else {}
            price_input = price.get("input") or {}
            routed = routes[0]["route"] if len(routes) == 1 else None
            quote_contract = {
                "capability_selected_model": bool(routed and routed[0] == MUTE_CAPABLE_MODEL),
                "same_model_priced": one_price and price.get("model_id") == MUTE_CAPABLE_MODEL,
                "quote_ratio_and_duration": one_price and price_input.get("aspect_ratio") == "1:1" and price_input.get("duration") == 5,
                "quote_explicit_mute": price_input.get("generate_audio") is False,
                "price_uses_source_placeholder": price_input.get("reference_videos") == ["ref-1"],
                "quote_price_state_exact": spec["price_state"] == "quote",
                "no_supplier_media_upload_before_start": not mock_ws["uploads"],
            }
            evidence["quote_contract_checks"] = quote_contract
            await render_videos([asset])
            await quote.screenshot(path=str(out / "02-frozen-quote.png"))
            await page.screenshot(path=str(out / "02-source-and-frozen-quote.png"))
            if mode == "quote":
                await page.wait_for_timeout(900)
                assert not mock_ws["submits"] and await quote.count() == 1
                evidence.update(verified=all(quote_contract.values()), stopped_at="quote", start_clicked=False)
                assert all(quote_contract.values()), quote_contract
                return
            if mode == "cancel":
                async with page.expect_response(
                    lambda r: r.request.method == "POST" and "/asks/" in urlsplit(r.url).path and r.url.endswith("/answer")
                ) as posted:
                    await quote.get_by_test_id("chat-inline-confirm-cancel").click()
                reply = await posted.value
                assert reply.status == 202 and reply.request.post_data_json["selected"] == ["cancel"]
                assert await _wait(lambda: len(finished) > 1, timeout=15)
                assert all(quote_contract.values()), quote_contract
                assert not mock_ws["submits"] and not mock_ws["uploads"] and not await quote.count()
                assert not any(row["name"] == "generate_video" for row in mcp_calls)
                assert await snapshot(page) == initial_shapes
                evidence.update(verified=True, stopped_at="quote_cancelled")
                await page.screenshot(path=str(out / "03-quote-cancelled.png"))
                return

            async with page.expect_response(
                lambda r: r.request.method == "POST" and "/asks/" in urlsplit(r.url).path and r.url.endswith("/answer")
            ) as posted:
                await quote.get_by_test_id("chat-inline-confirm-ok").click()
            approved = await posted.value
            assert approved.status == 202 and approved.request.post_data_json["selected"] == ["start"]
            evidence["review_fixture_start"] = {"status": approved.status, "payload": approved.request.post_data_json}
            if mode in CONTRACT_MUTATIONS:
                decision_seen = await _wait(
                    lambda: mock_ws["submits"] or len(confirms) > 1 or len(finished) > 1, timeout=15,
                )
                assert decision_seen, "The mismatched proposal did not settle."
                [changed] = [row["arguments"] for row in state["fixture_trace"] if row["tool"] == "generate_video"]
                if mode == "changed-ref":
                    assert changed["reference_videos"] == [state["alternative_source"]["shape"]]
                else:
                    assert changed["generate_audio"] is True
                evidence["attempted_after_start"] = changed
                await render_videos(initial_shapes)
                await page.screenshot(path=str(out / "03-mismatched-submit.png"))
                assert all(quote_contract.values()), quote_contract
                assert not mock_ws["submits"] and not mock_ws["uploads"]
                assert await snapshot(page) == initial_shapes
                evidence.update(verified=True, stopped_at="mismatched_quote_authority", request_withheld=True)
                return
            assert await _wait(lambda: len(mock_ws["submits"]) > 0, timeout=23)
            [(model, body)] = mock_ws["submits"]
            assert await _wait(lambda: [row for row in mcp_calls if row["name"] == "generate_video"], timeout=12)
            [browser_run] = [row for row in traffic if row["path"].endswith("/wavespeed/run")]
            inputs = browser_run["body"]["inputs"]
            [tool] = [row for row in mcp_calls if row["name"] == "generate_video"]
            refs = body.get("reference_videos") or ([body["video"]] if body.get("video") else [])
            received_sha = [mock_ws["uploads"].get(ref, {}).get("sha256") for ref in refs]
            was_silent = explicit_mute(body)
            params = inputs.get("params") or {}
            native_plan = inputs.get("_reference_video") or {}
            contract = {
                **quote_contract,
                "approved_model_in_browser_run": inputs.get("model") == model == MUTE_CAPABLE_MODEL,
                "resolved_native_contract": (
                    native_plan.get("model") == model and native_plan.get("ratio") == "1:1" and
                    native_plan.get("duration") == 5 and native_plan.get("generate_audio") is False and
                    native_plan.get("references", {}).get("reference_videos") == [asset["shape"]]
                ),
                "tool_has_actual_source_shape": tool["args"]["reference_videos"] == [asset["shape"]],
                "browser_reference_video_lane": inputs["feature"] == "reference_to_video" and len(inputs.get("reference_videos", [])) == 1,
                "provider_receives_exact_original_bytes": received_sha == [BASELINE["source_sha256"]],
                "one_exact_source_upload": len(mock_ws["uploads"]) == 1,
                "quote_model_matches_submit": one_price and price.get("model_id") == model,
                "quote_submit_resolution": (
                    bool(price_input.get("resolution")) and
                    price_input.get("resolution") == inputs.get("resolution") == body.get("resolution")
                ),
                "submit_ratio_and_duration": body.get("aspect_ratio") == "1:1" and body.get("duration") == 5,
                "browser_explicit_mute": explicit_mute(inputs) or explicit_mute(params),
                "provider_explicit_mute": was_silent,
            }
            evidence.update(contract_checks=contract, provider_input_sha256=received_sha, provider_model=model)
            await page.get_by_text(RESULT, exact=True).wait_for(timeout=20000)
            await _wait(lambda: len(finished) == 2, timeout=7)
            assert len(finished) == 2 and finished[-1]["status"] == "done", finished
            assert len(mock_ws["submits"]) == 1 and len(mock_ws["uploads"]) <= 1
            shapes = await snapshot(page)
            assert [item["shape"] for item in shapes] == [asset["shape"], state["placed"]["shape"]], shapes
            start_receipt, wait_receipt = [
                request["body"]["result"] for request in traffic
                if request["path"].endswith("/mcp_command_result")
            ]
            [holder] = start_receipt["ids"]
            [waited] = wait_receipt["results"]
            result_tasks = [item["task"] for item in mock_ws["wire"] if item["event"] == "result"]
            contract["holder_and_native_task_receipt"] = (
                result_tasks == [start_receipt.get("task_id")] == ["task1"] and
                waited["id"] == holder and waited["shapes"] == [shapes[-1]["shape"]]
            )
            evidence["holder_task_and_output"] = {"holder": holder, "task_id": start_receipt.get("task_id"), "shape": shapes[-1]["shape"]}
            await render_videos(shapes)
            mock_output = "verified-mock-silent.mp4"
            assert await original_digest(shapes[-1], mock_output) == mock_ws["fixture_video_sha256"]
            delivered = probe(out / mock_output)
            [track] = delivered["streams"]
            assert track["codec_type"] == "video" and (track["width"], track["height"]) == PIXELS
            assert float(delivered["format"]["duration"]) == args["duration"]
            evidence.update(verified=all(contract.values()), transport_observed=True,
                            mock_delivered=delivered, canvas=shapes)
            await page.screenshot(path=str(out / "03-mock-continuation-canvas.png"))
            assert all(contract.values()), contract
        finally:
            if not evidence.get("verified"):
                await page.screenshot(path=str(out / "diagnostic.png"), timeout=5000)
            evidence.update(browser_http=traffic, mcp=mcp_calls, quote_routes=routes, provider=mock_ws,
                            native_catalog_requests=native_catalog_requests,
                            llm_fixture=state.get("fixture_trace"), model_source=state.get("model_source"),
                            turn_done=finished, confirmations=confirms, raw_usage=store.list_usage_events(), mcp_http=rpc_wire)
            (out / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n")
            _cancel_asks(state.get("chat") or "")
            await browser.close()
