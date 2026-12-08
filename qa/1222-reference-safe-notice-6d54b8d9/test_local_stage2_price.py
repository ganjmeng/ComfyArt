"""Native Local reprice confirmation through a loopback-only supplier."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

from aiohttp import web
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import gen_ledger, paid_handoff, providers
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _attached, _bind_open_project, _calls, _last_tool_json, _reply, _wait, local_agent, ws_forward
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url


MODEL = "openai/gpt-image-2.6-flare/text-to-image"
EDIT = "openai/gpt-image-2.6-flare/edit"
SKILL = "meta-ads-creative-director"
PROMPT = "AEROBREW Mini engineering direction board based on the two content samples in their given order."
BRIEF = Path(__file__).with_name("frozen-brief.txt").read_text(encoding="utf-8")
NAMES = ["first-content-sample.png", "second-content-sample.png"]


def png(size, label, color):
    image = Image.new("RGB", size, color)
    ImageDraw.Draw(image).text((16, 16), label, fill="white")
    data = BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


REFS = [png((288, 320), "Offline reference 1", "#20405e"),
        png((320, 264), "Offline reference 2", "#c3684a")]
REF_SHAS = [sha256(ref).hexdigest() for ref in REFS]
assert len(set(REF_SHAS)) == 2


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({model: host.FIXTURE[model] for model in (MODEL, EDIT)})
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    monkeypatch.setattr(host, "RESULT", png((2048, 1152), "OFFLINE TRANSPORT FIXTURE / Stage 2", "#244867"))
    real_handle = web.Application._handle
    state = None
    quote_lines, uploads, actions, timeline, polls, answered_quotes = [], [], [], [], [], []

    async def observe(server, request):
        path = request.path
        if request.method == "GET" and path.startswith("/api/v3/predictions/"):
            polls.append(True)
        elif request.method == "POST" and path == "/api/v3/model/price":
            body = await request.json()
            model = body["model_id"]
            usd = state["price"].get(model)
            quote_lines.append({"model": model, "input": body.get("input"), "usd": usd})
            timeline.append(["price", usd])
        elif request.method == "POST" and path.endswith("/answer"):
            body = await request.json()
            selected = body.get("selected") or [item["selected"] for item in body.get("answers", {}).values()]
            actions.append(selected)
            timeline.append(["answer", selected])
            match = re.search(r"/chats/([^/]+)/asks/([^/]+)/answer$", path)
            if match and selected in (["start"], ["cancel"]):
                answered_quotes.append((*match.groups(), selected[0]))
        elif request.method == "POST" and path == "/api/v3/media/upload/binary":
            parts = [(part.filename, bytes(await part.read())) async for part in await request.multipart() if part.filename]
            (filename, data), = parts
            url = str(request.url.with_path(f"/cdn/content-ref-{len(uploads) + 1}.png").with_query(None))
            uploads.append({"name": filename, "sha256": sha256(data).hexdigest(), "url": url})
            timeline.append(["upload", uploads[-1]["sha256"]])
            return web.json_response({"code": 200, "data": {"download_url": url}})
        elif request.method == "POST" and path in {f"/api/v3/{MODEL}", f"/api/v3/{EDIT}"}:
            timeline.append(["post", path.removeprefix("/api/v3/")])
            if state.get("provider_503"):
                state["submits"].append((path.removeprefix("/api/v3/"), await request.json()))
                return web.json_response({"code": 503, "data": {}}, status=503)
        return await real_handle(server, request)

    monkeypatch.setattr(web.Application, "_handle", observe)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"].update({MODEL: .75, EDIT: .75})
        state.update(quote_lines=quote_lines, uploads=uploads, actions=actions, timeline=timeline, polls=polls,
                     answered_quotes=answered_quotes)
        yield state


@pytest.mark.parametrize("scenario", ["cancel", "accept", "rerise", "provider-503"])
async def test_local_stage2_fresh_reprice(app_url, mock_ws, local_agent, ws_forward, monkeypatch, scenario):
    out = Path(os.environ["MANUAL_QUOTE_OUT"]) / scenario
    out.mkdir()
    provider, state = local_agent
    store = SqliteRunStore()
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins[0] == os.environ["LOCAL_PINNED_HEAD"] and pins[2] == os.environ["LOCAL_PINNED_DIST"]
    reprice = 1.20
    mock_ws["provider_503"] = scenario == "provider-503"
    refs = ["loose:0", "loose:1"]
    job = {"skill": SKILL, "stage": 2, "count": 1, "refs": refs, "ref_modes": ["content", "content"],
           "model": MODEL, "prompt": PROMPT, "ratio": "4:5"}
    ask = {"prompt": "主要投放在哪些位置？（可多选）", "options": [
        {"id": "A", "label": "Feed 4:5"}, {"id": "B", "label": "Story 9:16"}], "allow_other": True}
    quote = {"require_confirmation": True, "steps": [{"tool": "generate_image", "text": PROMPT, "arguments": job}]}
    app_uploads, delivered, browser, tool_results, handoff, canvas = [], [], [], [], [], {}
    planner_indices = []
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_threshold", LocalLlmProvider._threshold.__get__(provider))
    original_mcp = provider._mcp_call_tool
    original_take = paid_handoff.take

    async def capture(session, endpoint, name, arguments):
        text, media = await original_mcp(session, endpoint, name, arguments)
        if name in ("generate_image", "wait_generation"):
            row = json.loads(text)
            tool_results.append({"tool": name, "status": row.get("status"), "kind": row.get("kind"),
                                 "submitted": row.get("submitted"), "possibly_billed": row.get("possibly_billed"),
                                 "fallback_blocked": row.get("fallback_blocked"), "provider_quote_usd": row.get("provider_quote_usd")})
        return text, media

    def take(key, user, inputs):
        result = original_take(key, user, inputs)
        handoff.append({"model": result.model, "feature": result.feature,
                        "sealed_refs": [item.digest for item in result.references]})
        return result

    monkeypatch.setattr(provider, "_mcp_call_tool", capture)
    monkeypatch.setattr(paid_handoff, "take", take)

    def respond(messages, index):
        planner_indices.append(index)
        if index == 0:
            attached = _attached(messages)
            assert [(row["id"], row["name"]) for row in attached] == list(zip(refs, NAMES)), attached
            step = ("skill", {"action": "read", "name": SKILL})
        elif index == 1:
            step = ("ask_user", ask)
        elif index == 2:
            assert _last_tool_json(messages, "selected")["selected"] == ["A"]
            step = ("quote_plan", quote)
        elif index == 3:
            assert _last_tool_json(messages, "start")["start"] is True
            step = ("generate_image", job)
        elif index == 4 and scenario == "accept" and mock_ws["submits"] and _last_tool_json(messages, "ids"):
            step = ("wait_generation", {"ids": _last_tool_json(messages, "ids")["ids"], "timeout_s": 16})
        else:
            return _reply("本机参考图报价回放结束。")
        result = _calls(step)
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"local-stage2-content-{index}"
        return result

    state["respond"] = respond

    def receipt():
        return {"pins": pins, "scenario": scenario, "ref_sha256_order": REF_SHAS,
                "phase": 2, "placement": "Feed 4:5", "app_upload_count": len(app_uploads), "sent_ref_aliases": delivered,
                "browser_run": browser, "tool_results": tool_results, "canvas": canvas, "provider_price": mock_ws["quote_lines"],
                "provider_uploads": mock_ws["uploads"], "provider_submits": mock_ws["submits"], "handoff": handoff,
                "timeline": mock_ws["timeline"], "planner_indices": planner_indices, "supplier_poll_count": len(mock_ws["polls"]),
                "external_provider_requests": 0, "actual_spend_usd": "0"}

    async with async_playwright() as playwright:
        engine = await playwright.chromium.launch()
        context = await engine.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()

        def on_request(request):
            if request.method != "POST":
                return
            path = urlsplit(request.url).path
            if path.endswith("/upload/image"):
                app_uploads.append(True)
            elif re.search(r"/bot/chats/[^/]+/send$", path):
                delivered.extend([[item["id"], item["name"]] for item in request.post_data_json.get("refs", [])])

        page.on("request", on_request)
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light');localStorage.setItem('comfyart.e2e','1')")
        try:
            await page.goto(app_url)
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            await _bind_open_project(page)
            upload = page.locator('.ca-composer input[type="file"][multiple]').first
            await upload.set_input_files([{"name": name, "mimeType": "image/png", "buffer": data} for name, data in zip(NAMES, REFS)])
            chips = page.locator('[data-testid="composer-capsule"][data-loose]')
            await expect(chips).to_have_count(2)
            assert [await chip.get_attribute("title") for chip in await chips.all()] == NAMES
            assert len(app_uploads) == 2 and not mock_ws["uploads"]
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF + "\n这是本机工程报价测试，两份合成色样只用于验证内容参考顺序。")
            await composer.press("Enter")
            dock = page.get_by_test_id("question-dock")
            await dock.locator(".ca-q__opt").filter(has_text="Feed 4:5").click(timeout=15000)
            await dock.locator(".ca-q__submit").click()
            card = page.get_by_test_id("chat-inline-planquote").filter(has_text="75 积分")
            await expect(card).to_be_visible(timeout=16000)
            assert delivered == [list(pair) for pair in zip(refs, NAMES)]
            first, = mock_ws["quote_lines"]
            assert first["model"] == EDIT and first["usd"] == .75 and first["input"]["aspect_ratio"] == "16:9"
            assert len(first["input"]["images"]) == 2
            assert not mock_ws["submits"] and not mock_ws["uploads"]
            original_start = await card.get_by_test_id("chat-inline-confirm-ok").element_handle()
            await page.screenshot(path=out / "01-original-75-quote.png", animations="disabled")
            mock_ws["price"][EDIT] = reprice

            def wavespeed_run(response):
                return response.request.method == "POST" and urlsplit(response.url).path.endswith("/wavespeed/run")

            async def start_quote(quote_card):
                async with page.expect_response(wavespeed_run, timeout=30000) as observed:
                    await quote_card.get_by_test_id("chat-inline-confirm-ok").click()
                response = await observed.value
                envelope = response.request.post_data_json
                inputs = envelope["inputs"]
                data = await response.json()
                error = data.get("error") or {}
                browser.append({
                    "status": response.status, "kind": error.get("kind"), "message": error.get("message"),
                    "has_internal_ticket": bool(envelope.get("_paid_handoff")),
                    "feature": inputs.get("feature"), "model": inputs.get("model"),
                    "width": inputs.get("width"), "height": inputs.get("height"),
                    "images": [Path(value.split(" [", 1)[0]).name for value in inputs.get("images", [])],
                })
                row = browser[-1]
                assert row["has_internal_ticket"] and row["model"] == EDIT and row["feature"] == "image_edit"
                assert (row["width"], row["height"], row["images"]) == (2048, 1152, NAMES)
                return response, error

            response, error = await start_quote(card)
            assert response.status == 400 and error["kind"] == "approvedQuoteChanged"
            assert [row["sha256"] for row in mock_ws["uploads"]] == REF_SHAS
            assert [row["name"] for row in mock_ws["uploads"]] == NAMES
            assert handoff == [{"feature": "image_edit", "model": EDIT, "sealed_refs": REF_SHAS}]
            first_exact = mock_ws["quote_lines"][1]
            assert first_exact["model"] == EDIT and first_exact["usd"] == reprice
            assert first_exact["input"]["images"] == [row["url"] for row in mock_ws["uploads"]]
            assert first_exact["input"]["aspect_ratio"] == "16:9" and PROMPT in first_exact["input"]["prompt"]
            after_start = mock_ws["timeline"].index(["answer", ["start"]])
            assert not any(event[0] in {"upload", "post"} for event in mock_ws["timeline"][:after_start])
            assert not mock_ws["submits"] and not mock_ws["polls"]
            images = page.locator('.tl-shape[data-shape-type="image"] img')
            await expect(page.locator(".ca-gen-card")).to_have_count(0)
            await expect(images).to_have_count(0)
            active_start = page.get_by_test_id("chat-inline-confirm-ok")
            original_is_active = "(button) => button.isConnected && !button.disabled"
            assert not await original_start.evaluate(original_is_active)
            fresh = page.get_by_test_id("chat-inline-planquote").filter(has_text=re.compile(r"120\s*积分"))
            canvas.update(first_attempt_placeholder_count=0, first_attempt_delivered_images=0,
                          old_active_start_count=0, fresh_confirmation_count=await fresh.count())
            await page.screenshot(path=out / "02-price-changed-before-fresh-card.png", animations="disabled")
            await expect(fresh, "price rose to 120 but no fresh native confirmation appeared").to_be_visible(timeout=10000)
            canvas["fresh_confirmation_count"] = await fresh.count()
            assert not await original_start.evaluate(original_is_active)
            await expect(active_start).to_have_count(1)
            await expect(fresh.get_by_test_id("chat-inline-confirm-ok")).to_be_enabled()
            await expect(fresh.get_by_test_id("chat-inline-confirm-cancel")).to_be_enabled()
            assert not mock_ws["submits"] and [row["sha256"] for row in mock_ws["uploads"]] == REF_SHAS
            assert len(mock_ws["quote_lines"]) == 2
            assert planner_indices == [0, 1, 2, 3], "planner ran before fresh confirmation"
            await page.screenshot(path=out / "03-fresh-120-quote.png", animations="disabled")

            if scenario == "cancel":
                await fresh.get_by_test_id("chat-inline-confirm-cancel").click()
                assert await _wait(lambda: ["cancel"] in mock_ws["actions"], timeout=5)
                await expect(active_start).to_have_count(0)
                await expect(page.locator(".ca-gen-card")).to_have_count(0)
                await expect(images).to_have_count(0)
                assert len(browser) == 1 and not mock_ws["submits"] and not mock_ws["polls"]
                assert [row["sha256"] for row in mock_ws["uploads"]] == REF_SHAS
                assert len(mock_ws["quote_lines"]) == 2
                canvas.update(placeholder_count=0, delivered_images=0)
            else:
                if scenario == "rerise":
                    mock_ws["price"][EDIT] = 1.45
                response, error = await start_quote(fresh)
                await expect(active_start).to_have_count(0)
                starts = [index for index, event in enumerate(mock_ws["timeline"]) if event == ["answer", ["start"]]]
                assert len(starts) == 2
                assert all(event[0] != "post" for event in mock_ws["timeline"][:starts[1]])
                assert len(mock_ws["quote_lines"]) == 3
                uploaded = [row["sha256"] for row in mock_ws["uploads"]]
                assert uploaded in [REF_SHAS, REF_SHAS * 2]
                assert [row["name"] for row in mock_ws["uploads"]] in [NAMES, NAMES * 2]
                last = mock_ws["quote_lines"][-1]
                payload = last["input"]
                assert last["model"] == EDIT and len(payload["images"]) == 2
                reference_digest = {row["url"]: row["sha256"] for row in mock_ws["uploads"]}
                normalized_final = {**payload, "images": [reference_digest[url] for url in payload["images"]]}
                normalized_first = {**first_exact["input"], "images": REF_SHAS}
                assert normalized_final == normalized_first
                assert handoff == [{"feature": "image_edit", "model": EDIT, "sealed_refs": REF_SHAS}] * 2
                if scenario == "rerise":
                    assert last["usd"] == 1.45 and response.status == 400 and error["kind"] == "approvedQuoteChanged"
                    assert await _wait(lambda: state["result"] is not None, timeout=10)
                    await expect(active_start).to_have_count(0)
                    await expect(page.locator(".ca-gen-card")).to_have_count(0)
                    await expect(images).to_have_count(0)
                    assert not mock_ws["submits"] and not mock_ws["polls"]
                    canvas.update(placeholder_count=0, delivered_images=0, third_confirmation_shown=False)
                elif scenario == "provider-503":
                    assert last["usd"] == reprice and mock_ws["submits"] == [(EDIT, payload)]
                    assert response.status == 502 and error["kind"] == "noTaskId"
                    await expect(page.locator('.ca-gen-card[data-pending="true"]')).to_have_count(1)
                    await expect(images).to_have_count(0)
                    await expect(page.locator('.ca-run[data-key="error:paid_unconfirmed"]')).to_be_visible(timeout=10000)
                    await expect(page.locator('.ca-run[data-key="error:paid_unconfirmed"]').get_by_role("button", name="继续")).to_have_count(0)
                    assert not mock_ws["polls"] and len(mock_ws["submits"]) == 1
                    assert planner_indices == [0, 1, 2, 3], "planner ran again after uncertain paid submit"
                    (uncertain,) = [row for row in tool_results if row["possibly_billed"]]
                    assert uncertain["status"] == "unknown" and uncertain["fallback_blocked"] is True
                    (failure,) = [item for item in gen_ledger.failures() if item.get("kind") == "noTaskId"]
                    assert failure["reason"] == "submit returned HTTP 503" and failure["cost_usd"] is None
                    canvas.update(pending_holders=1, delivered_images=0, ledger_reason=failure["reason"])
                else:
                    assert last["usd"] == reprice and mock_ws["submits"] == [(EDIT, payload)]
                    assert response.status == 200
                    await expect(images).to_have_count(1)
                    canvas.update(delivered_images=1)
            (chat0, ask0, choice0), (chat1, ask1, choice1) = mock_ws["answered_quotes"]
            assert chat0 == chat1 and ask0 != ask1
            assert (choice0, choice1) == ("start", "cancel" if scenario == "cancel" else "start")
            canvas.update(same_chat_for_both_quotes=True, distinct_confirmation_ids=True)
            await page.screenshot(path=out / "04-after-second-decision.png", animations="disabled")
            (out / "receipt.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
        except Exception:
            await page.screenshot(path=out / "diagnostic.png", animations="disabled")
            (out / "diagnostic.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
            raise
        finally:
            await engine.close()
