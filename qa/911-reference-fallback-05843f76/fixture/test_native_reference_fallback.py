"""Drive genuine browser cards against ordered loopback-only reference uploads."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import traceback
from urllib.parse import urlencode, urljoin, urlsplit

from aiohttp import web
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import bot_turns, paid_handoff, wavespeed
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import (
    _attached, _bind_open_project, _calls, _last_tool_json, _reply, _wait, local_agent, ws_forward,
)
import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url


PRIMARY = "google/nano-banana-2.1/edit"
BACKUP = "openai/gpt-image-2.6-flare/edit"
BRIEF = "请先报价，以参考图 1 为主体，参考图 2 提供配色，做正方形图片编辑。"
NAMES = ["fallback-subject.png", "fallback-palette.png"]


def png(size, label, color):
    image = Image.new("RGB", size, color)
    ImageDraw.Draw(image).text((16, 16), label, fill="white")
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


REFS = [png((278, 330), "Reference 1 / subject", "#123c71"),
        png((303, 249), "Reference 2 / palette", "#ce7035")]
REF_SHAS = [sha256(data).hexdigest() for data in REFS]
RESULT = png((1024, 1024), "OFFLINE TRANSPORT FIXTURE", "#164346")


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({model: host.FIXTURE[model] for model in (PRIMARY, BACKUP)})
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    monkeypatch.setattr(host, "RESULT", RESULT)
    original = web.Application._handle
    state = None
    events, prices, uploads, actions, backup_posts = [], [], [], [], []

    async def intercept(server, request):
        path = request.path
        if request.method == "POST" and path == "/api/v3/model/price":
            body = await request.json()
            model = body["model_id"]
            inputs = body.get("input") or {}
            price = state["price"].get(model)
            if state.get("late_reprice") and model == BACKUP and any(
                str(value).startswith("http://127.0.0.1:") for value in inputs.get("images", [])
            ):
                price = 0.25
                prices.append({"model": model, "price": price, "input": inputs})
                events.append(["quote", model, price])
                return web.json_response({"code": 200, "data": {"model_id": model, "price": price,
                                                               "unit_price": price, "currency": "USD"}})
            prices.append({"model": model, "price": price, "input": inputs})
            events.append(["quote", model, price])
        elif request.method == "POST" and path.endswith("/answer"):
            selected = (await request.json())["selected"]
            actions.append(selected)
            events.append(["answer", selected])
        elif request.method == "POST" and path == "/api/v3/media/upload/binary":
            received = [(part.filename, bytes(await part.read())) async for part in await request.multipart()]
            files = [(name, data) for name, data in received if name]
            assert len(files) == 1
            name, data = files[0]
            url = str(request.url.with_path(f"/cdn/reference-{len(uploads) + 1}.png").with_query(None))
            uploads.append({"name": name, "sha256": sha256(data).hexdigest(), "url": url})
            events.append(["upload", uploads[-1]["sha256"]])
            return web.json_response({"code": 200, "data": {"download_url": url}})
        elif request.method == "GET" and path == "/api/v3/predictions/task1/result":
            events.append(["result", "primary-model-offline"])
            return web.json_response({"code": 200, "data": {"id": "task1", "status": "failed",
                                      "outputs": [], "error": "model is unavailable"}})
        elif request.method == "POST" and path == f"/api/v3/{BACKUP}":
            backup_posts.append(await request.json())
            assert actions == [["start"], ["yes"], ["start"]], actions
            events.append(["submit", BACKUP])
        elif request.method == "POST" and path == f"/api/v3/{PRIMARY}":
            events.append(["submit", PRIMARY])
        return await original(server, request)

    monkeypatch.setattr(web.Application, "_handle", intercept)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"].update({PRIMARY: 0.09, BACKUP: 0.17})
        state.update(events=events, prices=prices, uploads=uploads, actions=actions, backup_posts=backup_posts)
        yield state


@pytest.mark.parametrize("decision", ["start", "reprice", "late-reprice", "replace-source"])
async def test_native_reference_fallback(app_url, mock_ws, local_agent, ws_forward, monkeypatch, decision):
    out = Path(os.environ["FALLBACK_QUOTE_OUT"]) / decision
    out.mkdir()
    provider, state = local_agent
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    terminal, browser_submissions, sent, handoff_checks = [], [], [], []
    broadcast = bot_turns.broadcast
    store = SqliteRunStore()
    args = {"prompt": "Use reference 1 as subject and reference 2 as palette", "count": 1,
            "ratio": "1:1", "refs": ["loose:0", "loose:1"]}

    def terminal_receipt(event, payload):
        if event == "turn_done":
            terminal.append(payload)
        return broadcast(event, payload)

    def respond(messages, index):
        if index == 0:
            attached = _attached(messages)
            assert [(item["id"], item["name"]) for item in attached] == list(zip(args["refs"], NAMES)), attached
            result = _calls(("quote_plan", {"require_confirmation": True, "steps": [{
                "tool": "generate_image", "text": "两张参考图按上传顺序编辑", "arguments": args}]}))
        elif index == 1:
            result = _calls(("generate_image", args))
        elif index == 2 or (index == 3 and mock_ws["backup_posts"]):
            result = _calls(("wait_generation", {"ids": _last_tool_json(messages, "ids")["ids"], "timeout_s": 15}))
        else:
            return _reply("备用编辑模型回合已完成。")
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"native-reference-fallback-{index}"
        return result

    state["respond"] = respond
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_threshold", LocalLlmProvider._threshold.__get__(provider))
    monkeypatch.setattr(bot_turns, "broadcast", terminal_receipt)

    original_take = paid_handoff.take
    original_upload = getattr(wavespeed, "_approved_reference_urls", None)

    def frames(exc):
        return [{"module": Path(row.filename).name, "line": row.lineno, "function": row.name}
                for row in traceback.extract_tb(exc.__traceback__) if row.filename.endswith(("paid_handoff.py", "wavespeed.py"))]

    def take_handoff(key, user, inputs):
        try:
            result = original_take(key, user, inputs)
        except paid_handoff.HandoffRefused as exc:
            handoff_checks.append({"step": "take", "ok": False, "frames": frames(exc)})
            raise
        handoff_checks.append({"step": "take", "ok": True, "feature": result.feature, "model": result.model,
                               "sealed_sha256_order": [ref.digest for ref in result.references]})
        return result

    async def approved_urls(session, schema, handoff):
        config = (schema.get("properties") or {}).get("images") or {}
        event = {"step": "approved_reference_urls", "schema_images": {key: config[key]
                 for key in ("type", "maxItems", "anyOf", "oneOf") if key in config}}
        try:
            result = await original_upload(session, schema, handoff)
        except paid_handoff.HandoffRefused as exc:
            handoff_checks.append({**event, "ok": False, "frames": frames(exc)})
            raise
        handoff_checks.append({**event, "ok": True, "uploaded": len(result)})
        return result

    monkeypatch.setattr(paid_handoff, "take", take_handoff)
    if original_upload is not None:
        monkeypatch.setattr(wavespeed, "_approved_reference_urls", approved_urls)

    def receipt():
        return {"pins": pins, "decision": decision, "input_sha256_order": REF_SHAS,
                "prices": mock_ws["prices"], "uploads": mock_ws["uploads"], "events": mock_ws["events"],
                "supplier_posts": mock_ws["submits"], "backup_posts": mock_ws["backup_posts"],
                "browser_run_requests": browser_submissions, "chat_reference_ids": sent,
                "handoff_checks": handoff_checks,
                "terminal": [item.get("status") for item in terminal], "external_provider_requests": 0,
                "supplier_cost_usd": "0"}

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                            service_workers="block", accept_downloads=True)
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light');localStorage.setItem('comfyart.e2e','1')")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))

        def wire(request):
            path = urlsplit(request.url).path
            if request.method != "POST":
                return
            if path.endswith("/wavespeed/run"):
                value = request.post_data_json.get("inputs", {})
                browser_submissions.append({"model": value.get("model"), "feature": value.get("feature"),
                                            "images": value.get("images"), "image": value.get("image")})
            elif re.search(r"/bot/chats/[^/]+/send$", path):
                sent.extend((item["id"], item.get("name")) for item in request.post_data_json.get("refs", []))

        page.on("request", wire)
        images = page.locator('.tl-shape[data-shape-type="image"]')
        composer = page.locator(".ca-composer__input")
        try:
            # The landing file chooser writes ordinary local uploads. Opening the supported
            # legacy link puts those same URLs into the composer as actual loose references.
            await page.goto(app_url)
            upload_control = page.locator('.ca-landing__box input[type="file"]').first
            browser_uploads = []
            page.on("response", lambda response: browser_uploads.append(response)
                    if response.request.method == "POST" and urlsplit(response.url).path.endswith("/upload/image") else None)
            await upload_control.set_input_files([{"name": name, "mimeType": "image/png", "buffer": data}
                                                   for name, data in zip(NAMES, REFS)])
            assert await _wait(lambda: len(browser_uploads) == 2, timeout=12), browser_uploads
            rows = [await response.json() for response in browser_uploads]
            assert [row["name"] for row in rows] == NAMES, rows
            paths = ["/api/view?" + urlencode({"filename": row["name"], "type": row["type"],
                                               "subfolder": row["subfolder"]}) for row in rows]
            query = urlencode([("project", f"fallback-reference-{decision}"), ("new", "1"),
                               ("skill", "ai-model"), *(("ref", path) for path in paths)])
            await page.goto(app_url + "?" + query)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            await _bind_open_project(page)
            chips = page.locator('[data-testid="composer-capsule"][data-loose]')
            await expect(chips).to_have_count(2)
            assert [await chip.get_attribute("title") for chip in await chips.all()] == NAMES
            await expect(images).to_have_count(0)
            await expect(page.get_by_test_id("composer-skill-chip")).to_be_visible()
            await composer.press("Backspace")
            await expect(page.get_by_test_id("composer-skill-chip")).to_have_count(0)
            await expect(chips).to_have_count(2)
            assert provider._threshold() == 0.50
            await composer.fill(BRIEF)
            await composer.press("Enter")
            await expect(page.locator('.ca-chat__user [data-testid="user-ref-chip"]')).to_have_count(2)
            main = page.get_by_test_id("chat-inline-planquote").filter(has_text="9 积分")
            await expect(main).to_be_visible(timeout=14000)
            await expect(main).to_contain_text(re.compile("Nano Banana", re.I))
            assert sent == list(zip(args["refs"], NAMES)), sent
            assert not mock_ws["submits"] and not mock_ws["uploads"]
            await page.screenshot(path=out / "01-primary-quote.png", animations="disabled")

            async def answer(click, selected):
                async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as pending:
                    await click()
                response = await pending.value
                assert response.status == 202 and response.request.post_data_json["selected"] == [selected]

            await answer(main.get_by_test_id("chat-inline-confirm-ok").click, "start")
            switch = page.get_by_role("button", name=re.compile("换备用模型"))
            await expect(switch).to_be_visible(timeout=25000)
            assert [model for model, _ in mock_ws["submits"]] == [PRIMARY], mock_ws["submits"]
            assert [upload["sha256"] for upload in mock_ws["uploads"]] == REF_SHAS
            assert mock_ws["submits"][0][1]["images"] == [item["url"] for item in mock_ws["uploads"]]
            await switch.click()
            await answer(page.locator(".ca-q").filter(has=switch).locator(".ca-q__submit").click, "yes")
            backup = page.get_by_test_id("chat-inline-planquote").filter(has_text="17 积分")
            await expect(backup).to_contain_text(re.compile("Flare", re.I), timeout=10000)
            assert not mock_ws["backup_posts"] and len(mock_ws["uploads"]) == 2
            await page.screenshot(path=out / "02-backup-quote.png", animations="disabled")

            if decision == "reprice":
                mock_ws["price"][BACKUP] = 0.25
                mock_ws["events"].append(["changed-price", BACKUP, 0.25])
            elif decision == "late-reprice":
                mock_ws["late_reprice"] = True
                mock_ws["events"].append(["changed-price-for-final-image-urls", BACKUP, 0.25])
            elif decision == "replace-source":
                import folder_paths
                target = Path(folder_paths.get_input_directory()) / rows[1]["subfolder"] / NAMES[1]
                assert target.read_bytes() == REFS[1]
                changed = png((303, 249), "Changed after fallback quote", "#215fad")
                target.write_bytes(changed)
                mock_ws["events"].append(["changed-reference", NAMES[1], sha256(changed).hexdigest()])

            await answer(backup.get_by_test_id("chat-inline-confirm-ok").click, "start")
            assert await _wait(lambda: terminal, timeout=35)
            accepted = decision == "start"
            assert [model for model, _ in mock_ws["submits"]] == ([PRIMARY, BACKUP] if accepted else [PRIMARY])
            assert len(mock_ws["backup_posts"]) == int(accepted)
            backup_prices = [item for item in mock_ws["prices"] if item["model"] == BACKUP]
            if accepted:
                assert terminal[-1].get("status") == "done"
                assert [upload["sha256"] for upload in mock_ws["uploads"]] == REF_SHAS * 2
                assert mock_ws["backup_posts"][0]["images"] == [item["url"] for item in mock_ws["uploads"][2:]]
                assert backup_prices[-1]["input"] == mock_ws["backup_posts"][0]
                assert browser_submissions[-1]["model"] == BACKUP
                assert browser_submissions[-1]["feature"] == "image_edit"
                await expect(images).to_have_count(1)
                src = await images.locator("img").get_attribute("src")
                rendered = await page.request.get(urljoin(page.url, src))
                assert rendered.ok and await rendered.body() == RESULT
            else:
                assert terminal[-1].get("status") == "error"
                reapproval = page.get_by_text("已确认的备用型号或价格已失效，未提交、未扣费。请重新报价。", exact=True)
                await expect(reapproval.and_(page.locator(":visible")).first).to_be_visible(timeout=3000)
                await expect(images).to_have_count(0)
                upload_shas = [upload["sha256"] for upload in mock_ws["uploads"]]
                if decision == "reprice":
                    assert backup_prices[-1]["price"] == 0.25
                    if os.environ.get("FALLBACK_REQUIRE_ZERO_UPLOAD") == "1":
                        assert upload_shas == REF_SHAS
                    else:
                        assert upload_shas in (REF_SHAS, REF_SHAS * 2)
                elif decision == "late-reprice":
                    assert upload_shas == REF_SHAS * 2
                    assert backup_prices[-1]["price"] == 0.25
                    assert backup_prices[-1]["input"]["images"] == [item["url"] for item in mock_ws["uploads"][2:]]
                else:
                    assert upload_shas == REF_SHAS
            await page.screenshot(path=out / "03-terminal.png", animations="disabled")
            (out / "receipt.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
        except Exception:
            await page.screenshot(path=out / "diagnostic.png", animations="disabled")
            body = (await page.locator("body").inner_text())[-4000:]
            (out / "diagnostic.json").write_text(json.dumps({**receipt(), "page": body}, ensure_ascii=False, indent=2) + "\n")
            raise
        finally:
            await browser.close()
