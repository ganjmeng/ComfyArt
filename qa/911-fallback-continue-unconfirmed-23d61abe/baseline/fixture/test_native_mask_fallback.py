"""Observe an explicit Continue after one accepted regional fallback has no task ID."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import traceback
from urllib.parse import urljoin, urlsplit

from aiohttp import web
import numpy as np
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import bot_turns, chat_store, gen_ledger, paid_handoff, wavespeed
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import (
    _attached, _bind_open_project, _calls, _last_tool_json, _reply, _wait, local_agent, ws_forward,
)
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url


PRIMARY = "openai/gpt-image-2.6-sunburst/edit"
BACKUP = "openai/gpt-image-2.6-flare/edit"
BRIEF = "请先报价，保留画布参考图，在指定矩形内局部重绘为亮绿色。"
PROMPT = "Paint the instructed rectangle bright green"
SOURCE_NAME = "region-transport-source.png"
SIZE = (768, 544)
RECT = {"x": 280, "y": 190, "w": 144, "h": 120}
CROP = (160, 58, 544, 442)


def png(image):
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def make_source():
    y, x = np.indices((SIZE[1], SIZE[0]))
    grid = ((x // 32 + y // 32) % 2).astype(bool)
    rgb = np.zeros((*grid.shape, 3), dtype=np.uint8)
    rgb[grid] = (32, 75, 109)
    rgb[~grid] = (112, 132, 157)
    source = Image.fromarray(rgb)
    ImageDraw.Draw(source).text((21, 20), "SOURCE / OFFLINE TRANSPORT FIXTURE", fill="white")
    return source


SOURCE_IMAGE = make_source()
SOURCE = png(SOURCE_IMAGE)
EXPECTED_CROP = png(SOURCE_IMAGE.crop(CROP))


def digest(data):
    return sha256(data).hexdigest()


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({model: host.FIXTURE[model] for model in (PRIMARY, BACKUP)})
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    monkeypatch.setattr(host, "RESULT", SOURCE)
    original = web.Application._handle
    state = None
    events, prices, uploads, actions, backup_posts = [], [], [], [], []

    async def intercept(server, request):
        path = request.path
        if request.method == "POST" and path == "/api/v3/model/price":
            body = await request.json()
            model = body["model_id"]
            price = state["price"].get(model)
            prices.append({"model": model, "price": price, "input": body.get("input")})
            events.append(["quote", model, price])
        elif request.method == "POST" and path.endswith("/answer"):
            selected = (await request.json())["selected"]
            actions.append(selected)
            events.append(["answer", selected])
        elif request.method == "POST" and path == "/api/v3/media/upload/binary":
            files = [(part.filename, bytes(await part.read())) async for part in await request.multipart() if part.filename]
            assert len(files) == 1
            name, data = files[0]
            url = str(request.url.with_path(f"/cdn/regional-input-{len(uploads) + 1}.png").with_query(None))
            with Image.open(BytesIO(data)) as image:
                uploads.append({"name": name, "sha256": digest(data), "url": url, "derived_crop_matches": data == EXPECTED_CROP,
                                "pixels": list(image.size), "mode": image.mode})
            events.append(["upload", uploads[-1]["sha256"]])
            return web.json_response({"code": 200, "data": {"download_url": url}})
        elif request.method == "GET" and (poll := re.fullmatch(r"/api/v3/predictions/([^/]+)/result", path)):
            job_id = poll.group(1)
            events.append(["poll", job_id])
            if job_id == "task1":
                events.append(["result", "primary-model-offline"])
                return web.json_response({"code": 200, "data": {"id": "task1", "status": "failed",
                                          "outputs": [], "error": "model is unavailable"}})
            return web.Response(status=404)
        elif request.method == "POST" and state.get("is_continuing") and path.removeprefix("/api/v3/") in {PRIMARY, BACKUP}:
            model_id = path.removeprefix("/api/v3/")
            if state["continue_posts"]:
                events.append(["witness_guard_refused_further_post", model_id])
                return web.json_response({"code": 403, "message": "local witness capped at one repeated POST"}, status=403)
            state["continue_posts"].append({"model": model_id, "payload": await request.json()})
            events.append(["continue_submit", model_id])
            # Halt the supplier simulation here, without a result or any additional job ID.
            return web.json_response({"code": 200, "data": {"status": "created"}})
        elif request.method == "POST" and path == f"/api/v3/{BACKUP}":
            backup_posts.append(await request.json())
            assert actions == [["start"], ["yes"], ["start"]], actions
            events.append(["submit", BACKUP])
            mode = state["missing_receipt_kind"]
            events.append(["receipt_lost", mode])
            if mode == "drop-connection":
                request.transport.abort()
                return web.Response(status=503)
            return web.json_response({"code": 200, "data": {"status": "created"}})
        elif request.method == "POST" and path == f"/api/v3/{PRIMARY}":
            events.append(["submit", PRIMARY])
        return await original(server, request)

    monkeypatch.setattr(web.Application, "_handle", intercept)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"].update({PRIMARY: 0.09, BACKUP: 0.17})
        state.update(events=events, prices=prices, uploads=uploads, actions=actions, backup_posts=backup_posts,
                     continue_posts=[], is_continuing=False)
        yield state


@pytest.mark.parametrize("decision", ["missing-task-id"])
async def test_native_mask_fallback(app_url, mock_ws, local_agent, ws_forward, monkeypatch, decision):
    out = Path(os.environ["FALLBACK_QUOTE_OUT"]) / decision
    out.mkdir()
    provider, state = local_agent
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    terminal, browser_runs, sent, app_uploads, handoff_checks, tool_results = [], [], [], [], [], []
    continuation = {"planner_operations": [], "start_clicked": False}
    holder_verified = False
    expect_blocked = os.environ.get("CONTINUE_EXPECTATION") == "blocked"
    mock_ws["missing_receipt_kind"] = decision
    broadcast = bot_turns.broadcast
    store = SqliteRunStore()
    edit_args = {"prompt": PROMPT, "x": RECT["x"], "y": RECT["y"], "width": RECT["w"], "height": RECT["h"]}

    def terminal_receipt(event, payload):
        if event == "turn_done":
            terminal.append(payload)
        return broadcast(event, payload)

    def respond(messages, index):
        if mock_ws["is_continuing"]:
            operations = continuation["planner_operations"]
            if not operations:
                operations.append("quote_plan")
                result = _calls(("quote_plan", {"require_confirmation": True, "steps": [{
                    "tool": "edit_region", "text": "选区重绘", "arguments": edit_args}]}))
            elif len(operations) == 1:
                operations.append("edit_region")
                result = _calls(("edit_region", edit_args))
            else:
                operations.append("end-without-delivery")
                return _reply("继续测试已结束，供应商仍没有可核对的任务回执。")
        elif index == 0:
            attached = _attached(messages)
            assert len(attached) == 1 and attached[0]["id"].startswith("shape:") and attached[0]["name"] == SOURCE_NAME, attached
            assert [(row["id"], row["name"]) for row in sent] == [(attached[0]["id"], SOURCE_NAME)], sent
            edit_args["id"] = attached[0]["id"]
            result = _calls(("quote_plan", {"require_confirmation": True, "steps": [{
                "tool": "edit_region", "text": "选区重绘", "arguments": edit_args}]}))
        elif index == 1:
            result = _calls(("edit_region", edit_args))
        elif index == 2:
            result = _calls(("wait_generation", {"ids": _last_tool_json(messages, "ids")["ids"], "timeout_s": 15}))
        else:
            return _reply("备用提交尚无请求回执，结果待确认。")
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"native-mask-fallback-{index}"
        return result

    state["respond"] = respond
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_threshold", LocalLlmProvider._threshold.__get__(provider))
    monkeypatch.setattr(bot_turns, "broadcast", terminal_receipt)
    original_mcp = provider._mcp_call_tool

    async def collect_tool_result(session, endpoint, name, arguments):
        result, media = await original_mcp(session, endpoint, name, arguments)
        if name == "edit_region" and arguments.get("fallback_for") and not mock_ws["is_continuing"]:
            response = json.loads(result)
            tool_results.append({key: response.get(key) for key in (
                "status", "possibly_billed", "fallback_blocked", "generation_succeeded", "error", "ids",
            )})
        return result, media

    monkeypatch.setattr(provider, "_mcp_call_tool", collect_tool_result)

    original_take = paid_handoff.take
    original_paste = getattr(wavespeed, "_approved_paste", None)

    def frames(exc):
        return [{"module": Path(row.filename).name, "line": row.lineno, "function": row.name}
                for row in traceback.extract_tb(exc.__traceback__) if row.filename.endswith(("paid_handoff.py", "wavespeed.py"))]

    def take(key, user, inputs):
        try:
            result = original_take(key, user, inputs)
        except paid_handoff.HandoffRefused as exc:
            handoff_checks.append({"step": "take", "ok": False, "frames": frames(exc)})
            raise
        region = getattr(result, "region", None)
        handoff_checks.append({"step": "take", "ok": True, "rect": region.rect if region else None,
                               "approved_model": result.model, "sealed_source_sha256": [ref.digest for ref in result.references]})
        return result

    def approved_paste(handoff):
        try:
            result = original_paste(handoff)
        except paid_handoff.HandoffRefused as exc:
            handoff_checks.append({"step": "approved_paste", "ok": False, "frames": frames(exc)})
            raise
        original, box, mask, crop = result
        handoff_checks.append({"step": "approved_paste", "ok": True, "source_sha256": digest(original),
                               "box": box, "mask_sha256": digest(mask), "crop_sha256": digest(crop)})
        return result

    monkeypatch.setattr(paid_handoff, "take", take)
    if original_paste is not None:
        monkeypatch.setattr(wavespeed, "_approved_paste", approved_paste)

    def receipt():
        failures = [{key: row.get(key) for key in ("provider", "model", "kind", "task_id", "generation_succeeded",
                                                    "possibly_billed", "cost_usd", "reason")}
                    for row in gen_ledger.failures() if row.get("model") == BACKUP]
        usage = [{key: row.get(key) for key in ("kind", "tool", "status", "amount_usd", "reason")}
                 for row in store.list_usage_events() if row.get("tool") == "edit_region" and row.get("kind") == "paid_call"]
        return {"pins": pins, "decision": decision, "source_fixture_sha256": digest(SOURCE), "source_pixels": list(SIZE),
                "expected_crop_sha256": digest(EXPECTED_CROP), "expected_crop_box_xyxy": list(CROP), "rectangle": RECT,
                "prices": mock_ws["prices"], "uploads": mock_ws["uploads"], "events": mock_ws["events"],
                "supplier_posts": mock_ws["submits"], "backup_posts": mock_ws["backup_posts"], "terminal": terminal[-1].get("status") if terminal else None,
                "browser_run_requests": browser_runs, "browser_image_uploads": len(app_uploads), "chat_shape_refs": sent,
                "handoff_checks": handoff_checks, "pending_holder_verified": holder_verified,
                "fallback_tool_results": tool_results, "fallback_ledger_rows": failures, "local_paid_usage_rows": usage,
                "continuation": {**continuation, "observed_provider_posts": mock_ws["continue_posts"]},
                "external_provider_requests": 0, "supplier_cost_usd": "0"}

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                            service_workers="block", accept_downloads=True)
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light');localStorage.setItem('comfyart.e2e','1')")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))

        def wire(request):
            if request.method != "POST":
                return
            path = urlsplit(request.url).path
            if path.endswith("/wavespeed/run"):
                body = request.post_data_json
                browser_runs.append({"inputs": body.get("inputs", {}), "protected_ticket_present": bool(body.get("_paid_handoff"))})
            elif path.endswith("/upload/image"):
                app_uploads.append(path)
            elif re.search(r"/bot/chats/[^/]+/send$", path):
                sent.extend({key: ref[key] for key in ("id", "name", "src")} for ref in request.post_data_json.get("refs", []))

        page.on("request", wire)
        images = page.locator('.tl-shape[data-shape-type="image"] img')
        try:
            await page.goto(app_url + f"?project=region-mask-{decision}&new=1")
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            await _bind_open_project(page)
            await page.locator('.ca-dock input[type="file"][multiple]').set_input_files(
                {"name": SOURCE_NAME, "mimeType": "image/png", "buffer": SOURCE})
            await expect(images).to_have_count(1)
            await images.first.click()
            await expect(page.locator('.ca-composer__chips [data-testid="user-ref-chip"]')).to_have_count(1)
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            await composer.press("Enter")
            main = page.get_by_test_id("chat-inline-planquote").filter(has_text="9 积分")
            await expect(main).to_contain_text(re.compile("Sunburst", re.I), timeout=14000)
            assert len(sent) == 1 and sent[0]["id"].startswith("shape:")
            original = await page.request.get(urljoin(page.url, sent[0]["src"]))
            assert original.ok and await original.body() == SOURCE
            assert len(app_uploads) == 1 and not mock_ws["submits"] and not mock_ws["uploads"]
            await page.screenshot(path=out / "01-primary-quote.png", animations="disabled")

            async def answer(click, selected):
                async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as pending:
                    await click()
                response = await pending.value
                assert response.status == 202 and response.request.post_data_json["selected"] == [selected]

            await answer(main.get_by_test_id("chat-inline-confirm-ok").click, "start")
            switch = page.get_by_role("button", name=re.compile("换备用模型"))
            await expect(switch).to_be_visible(timeout=25000)
            assert len(app_uploads) == 2 and len(browser_runs) == 1, (app_uploads, browser_runs)
            legacy = browser_runs[0]
            assert legacy["inputs"].get("mask") and legacy["inputs"].get("paste") and not legacy["protected_ticket_present"]
            assert [model for model, _ in mock_ws["submits"]] == [PRIMARY]
            assert len(mock_ws["uploads"]) == 1 and mock_ws["uploads"][0]["derived_crop_matches"]
            await switch.click()
            await answer(page.locator(".ca-q").filter(has=switch).locator(".ca-q__submit").click, "yes")
            backup = page.get_by_test_id("chat-inline-planquote").filter(has_text="17 积分")
            await expect(backup).to_contain_text(re.compile("Flare", re.I), timeout=10000)
            assert not mock_ws["backup_posts"] and len(mock_ws["uploads"]) == 1 and len(app_uploads) == 2
            await page.screenshot(path=out / "02-backup-quote.png", animations="disabled")

            await answer(backup.get_by_test_id("chat-inline-confirm-ok").click, "start")
            assert await _wait(lambda: terminal, timeout=35)
            assert len(app_uploads) == 2 and len(browser_runs) == 2, (app_uploads, browser_runs)
            protected = browser_runs[-1]
            assert protected["protected_ticket_present"]
            job = protected["inputs"]
            assert set(job) == {"feature", "model", "image", "region", "prompt", "confirmed"}
            assert job["feature"] == "image_edit" and job["model"] == BACKUP and job["region"] == RECT
            assert job["image"].endswith(" [input]") and job["prompt"] == PROMPT and job["confirmed"] is True
            assert [event for event in mock_ws["events"] if event[0] == "submit"] == [["submit", PRIMARY], ["submit", BACKUP]]
            assert len(mock_ws["backup_posts"]) == 1
            assert len(mock_ws["uploads"]) == 2 and mock_ws["uploads"][-1]["derived_crop_matches"]
            assert {event[1] for event in mock_ws["events"] if event[0] == "poll"} == {"task1"}
            assert terminal[-1].get("status") != "done"
            assert len(tool_results) == 1, tool_results
            result = tool_results[0]
            assert result["status"] == "unknown" and result["possibly_billed"] and result["fallback_blocked"], result
            assert not result["ids"] and not result["generation_succeeded"], result
            check = receipt()
            assert len(check["fallback_ledger_rows"]) == 1, check["fallback_ledger_rows"]
            failure = check["fallback_ledger_rows"][0]
            assert failure["kind"] == "noTaskId" and failure["task_id"] is None and failure["possibly_billed"] is True, failure
            assert failure["generation_succeeded"] is False and failure["cost_usd"] == 0.17, failure
            (unresolved_usage,) = [row for row in check["local_paid_usage_rows"] if row["status"] == "unknown"]
            assert unresolved_usage["amount_usd"] is None, unresolved_usage
            # The real holder must remain on the production canvas, visibly pending, with only the original image.
            await page.evaluate("() => { window.__caEditor.zoomToFit() }")
            pending = page.locator('.ca-gen-card[data-pending="true"]')
            await expect(pending).to_have_count(1)
            await expect(pending.locator('.ca-gen-card__status')).to_contain_text("暂时无法确认处理结果，请勿重复提交")
            pending_job_ids = await page.evaluate("() => window.__caEditor.getCurrentPageShapes()"
                                                  ".filter(s => s.meta?.job?.uncertain).map(s => s.meta.job.id)")
            assert pending_job_ids == [""], pending_job_ids
            await expect(images).to_have_count(1)
            await expect(page.locator('.ca-chat__results img')).to_have_count(0)
            await expect(page.get_by_role("button", name=re.compile("换备用模型"))).to_have_count(0)
            await expect(pending).to_be_visible()
            assert len(mock_ws["backup_posts"]) == 1 and len(browser_runs) == 2
            holder_verified = True
            await page.screenshot(path=out / "03-before-continue.png", animations="disabled")

            continue_button = page.locator(".ca-run").get_by_role("button", name="继续", exact=True)
            if expect_blocked:
                guard_card = page.locator('.ca-run[data-key="error:paid_unconfirmed"]')
                await expect(guard_card).to_be_visible()
                await expect(guard_card).to_contain_text("结果待确认")
                await expect(continue_button).to_have_count(0)
                (paused,) = store.list_runs(chat_id=state["chat"], status="paused")
                terminal_before = len(terminal)
                prices_before = len(mock_ws["prices"])
                uploads_before = len(mock_ws["uploads"])
                browser_uploads_before = len(app_uploads)
                messages_before = len(chat_store.list_messages(state["chat"]))
                mock_ws["is_continuing"] = True
                response = await page.request.post(urljoin(page.url, f"/api/comfyart/bot/runs/{paused['id']}/continue"), data={"lang": "zh"})
                assert response.status == 409, response.status
                body = await response.json()
                error_code = body.get("code") or body.get("kind")
                if error_code is not None:
                    assert error_code == "paid_unconfirmed", body
                assert not await _wait(lambda: continuation["planner_operations"] or mock_ws["continue_posts"]
                                       or len(terminal) != terminal_before or len(mock_ws["prices"]) != prices_before
                                       or len(mock_ws["uploads"]) != uploads_before or len(app_uploads) != browser_uploads_before,
                                       timeout=1.6)
                await expect(page.get_by_test_id("chat-inline-confirm-ok")).to_have_count(0)
                await expect(pending).to_have_count(1)
                await expect(images).to_have_count(1)
                assert len(chat_store.list_messages(state["chat"])) == messages_before
                assert store.get_run(paused["id"])["status"] == "paused"
                continuation.update(outcome="blocked", continue_http=response.status, continue_error_code=error_code,
                                    visible_continue_count=0, provider_quotes_after_continue=[],
                                    fresh_quote_visible=False, provider_posts_before_fresh_start=0,
                                    new_chat_messages=0, run_still_paused=True)
                await page.screenshot(path=out / "05-after-continue.png", animations="disabled")
                (out / "receipt.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
                return

            await expect(continue_button).to_be_enabled()
            terminal_before = len(terminal)
            mock_ws["is_continuing"] = True
            async with page.expect_response(lambda r: r.request.method == "POST" and re.search(r"/bot/runs/[^/]+/continue$", urlsplit(r.url).path)) as response_future:
                await continue_button.click()
            response = await response_future.value
            continuation["continue_http"] = response.status
            # Wait for a new quote, an admitted repeat POST, or a completed resumed turn. The cap above
            # guarantees that no second repeated provider POST can go past the local simulation.
            new_card = page.get_by_test_id("chat-inline-planquote").filter(has_text="9 积分").get_by_test_id("chat-inline-confirm-ok")
            if response.ok:
                for _ in range(100):
                    if mock_ws["continue_posts"] or len(terminal) > terminal_before or await new_card.is_visible():
                        break
                    await page.wait_for_timeout(80)
                continuation["fresh_quote_visible"] = await new_card.is_visible()
                continuation["provider_posts_before_fresh_start"] = len(mock_ws["continue_posts"])
                if continuation["fresh_quote_visible"] and not mock_ws["continue_posts"]:
                    await page.screenshot(path=out / "04-continue-quote.png", animations="disabled")
                    continuation["start_clicked"] = True
                    await answer(new_card.click, "start")
                    assert await _wait(lambda: mock_ws["continue_posts"] or len(terminal) > terminal_before, timeout=15)
                else:
                    assert mock_ws["continue_posts"] or len(terminal) > terminal_before
            else:
                continuation["fresh_quote_visible"] = False
                continuation["provider_posts_before_fresh_start"] = len(mock_ws["continue_posts"])
                assert response.status in {400, 403, 404, 409, 422}

            continuation["terminal_statuses"] = [row.get("status") for row in terminal[terminal_before:]]
            continuation["provider_quotes_after_continue"] = [event[1:] for event in mock_ws["events"][
                next(index for index, event in enumerate(mock_ws["events"]) if event[0] == "receipt_lost") + 1:
            ] if event[0] == "quote"]
            continuation["outcome"] = "repeated-post" if mock_ws["continue_posts"] else "no-repeat-post"
            if mock_ws["continue_posts"]:
                (posted,) = mock_ws["continue_posts"]
                assert posted["payload"]["prompt"] == mock_ws["backup_posts"][0]["prompt"]
                assert mock_ws["uploads"][-1]["derived_crop_matches"]
            await page.screenshot(path=out / "05-after-continue.png", animations="disabled")
            (out / "receipt.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
        except Exception:
            await page.screenshot(path=out / "diagnostic.png", animations="disabled")
            (out / "diagnostic.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
            raise
        finally:
            await browser.close()
