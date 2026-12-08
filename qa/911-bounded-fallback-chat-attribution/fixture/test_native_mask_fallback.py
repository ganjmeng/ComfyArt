"""Check the production canvas's rectangular edit fallback against local supplier transport."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import traceback
from urllib.parse import parse_qs, urljoin, urlsplit

from aiohttp import web
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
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


PRIMARY = "openai/gpt-image-2.6-sunburst/edit"
BACKUP = "openai/gpt-image-2.6-flare/edit"
BRIEF = "请先报价，保留画布参考图，在指定矩形内局部重绘为亮绿色。"
PROMPT = "Paint the instructed rectangle bright green"
SOURCE_NAME = "region-transport-source.png"
SIZE = (768, 544)
RECT = {"x": 280, "y": 190, "w": 144, "h": 120}
CROP = (160, 58, 544, 442)
GREEN = (30, 240, 150)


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
SUPPLIER_FIXTURE = png(Image.new("RGB", (1024, 1024), GREEN))


def digest(data):
    return sha256(data).hexdigest()


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({model: host.FIXTURE[model] for model in (PRIMARY, BACKUP)})
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    monkeypatch.setattr(host, "RESULT", SUPPLIER_FIXTURE)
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


def diff_receipt(data):
    with Image.open(BytesIO(data)) as image:
        assert image.format == "PNG" and image.size == SIZE
        after = np.asarray(image.convert("RGB"))
    before = np.asarray(SOURCE_IMAGE)
    changed = np.any(before != after, axis=2)
    x0, y0, x1, y1 = CROP
    outside = changed.copy()
    outside[y0:y1, x0:x1] = False
    cx = RECT["x"] + RECT["w"] // 2
    cy = RECT["y"] + RECT["h"] // 2
    assert tuple(after[cy, cx]) == GREEN
    assert not np.any(outside)
    assert np.all(changed[RECT["y"] + 4:RECT["y"] + RECT["h"] - 4, RECT["x"] + 4:RECT["x"] + RECT["w"] - 4])

    # Recompute the target with public Pillow primitives, independently from the app’s crop and paste helpers.
    mask = Image.new("L", (x1 - x0, y1 - y0))
    x, y, w, h = [RECT[key] for key in ("x", "y", "w", "h")]
    ImageDraw.Draw(mask).rectangle((x - x0, y - y0, x - x0 + w - 1, y - y0 + h - 1), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(15.36))
    expected = SOURCE_IMAGE.copy()
    expected.paste(Image.new("RGB", mask.size, GREEN), (x0, y0), mask)
    maximum_difference = int(np.abs(after.astype(np.int16) - np.asarray(expected, dtype=np.int16)).max())
    assert maximum_difference <= 1
    ys, xs = np.nonzero(changed)
    feather_probe = (RECT["x"] - 6, cy)
    px, py = feather_probe
    assert changed[py, px] and tuple(after[py, px]) != GREEN
    return {"pixels": list(SIZE), "sha256": digest(data), "changed_pixels": int(changed.sum()),
            "changed_bounds_half_open": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
            "outside_crop_changed_pixels": int(outside.sum()), "independent_gaussian_composite_max_channel_error": maximum_difference,
            "center_pixel_rgb": after[cy, cx].tolist(), "feather_probe_xy": list(feather_probe),
            "feather_probe_rgb": after[py, px].tolist()}


@pytest.mark.parametrize("decision", ["start", "reprice", "replace-source"])
async def test_native_mask_fallback(app_url, mock_ws, local_agent, ws_forward, monkeypatch, decision):
    out = Path(os.environ["FALLBACK_QUOTE_OUT"]) / decision
    out.mkdir()
    provider, state = local_agent
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    terminal, browser_runs, sent, app_uploads, handoff_checks = [], [], [], [], []
    receipt_diff = None
    preview_owner = None
    broadcast = bot_turns.broadcast
    store = SqliteRunStore()
    edit_args = {"prompt": PROMPT, "x": RECT["x"], "y": RECT["y"], "width": RECT["w"], "height": RECT["h"]}

    def terminal_receipt(event, payload):
        if event == "turn_done":
            terminal.append(payload)
        return broadcast(event, payload)

    def respond(messages, index):
        if index == 0:
            attached = _attached(messages)
            assert len(attached) == 1 and attached[0]["id"].startswith("shape:") and attached[0]["name"] == SOURCE_NAME, attached
            assert [(row["id"], row["name"]) for row in sent] == [(attached[0]["id"], SOURCE_NAME)], sent
            edit_args["id"] = attached[0]["id"]
            result = _calls(("quote_plan", {"require_confirmation": True, "steps": [{
                "tool": "edit_region", "text": "选区重绘", "arguments": edit_args}]}))
        elif index == 1:
            result = _calls(("edit_region", edit_args))
        elif index == 2 or (index == 3 and mock_ws["backup_posts"]):
            result = _calls(("wait_generation", {"ids": _last_tool_json(messages, "ids")["ids"], "timeout_s": 15}))
        else:
            return _reply("本机局部重绘回放已结束。")
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"native-mask-fallback-{index}"
        return result

    state["respond"] = respond
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(provider, "_price_one", LocalLlmProvider._price_one.__get__(provider))
    monkeypatch.setattr(provider, "_threshold", LocalLlmProvider._threshold.__get__(provider))
    monkeypatch.setattr(bot_turns, "broadcast", terminal_receipt)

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
        return {"pins": pins, "decision": decision, "source_fixture_sha256": digest(SOURCE), "source_pixels": list(SIZE),
                "expected_crop_sha256": digest(EXPECTED_CROP), "expected_crop_box_xyxy": list(CROP), "rectangle": RECT,
                "prices": mock_ws["prices"], "uploads": mock_ws["uploads"], "events": mock_ws["events"],
                "supplier_posts": mock_ws["submits"], "backup_posts": mock_ws["backup_posts"], "terminal": terminal[-1].get("status") if terminal else None,
                "browser_run_requests": browser_runs, "browser_image_uploads": len(app_uploads), "chat_shape_refs": sent,
                "handoff_checks": handoff_checks, "native_result": receipt_diff, "preview_owner": preview_owner,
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
            if decision == "start":
                (out / "source-fixture.png").write_bytes(SOURCE)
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

            if decision == "reprice":
                mock_ws["price"][BACKUP] = 0.25
                mock_ws["events"].append(["changed-price", BACKUP, 0.25])
            elif decision == "replace-source":
                target = Path(wavespeed._local_path(sent[0]["src"]))
                assert target.read_bytes() == SOURCE
                changed = png(Image.new("RGB", SIZE, (90, 43, 159)))
                target.write_bytes(changed)
                mock_ws["events"].append(["changed-reference", SOURCE_NAME, digest(changed)])

            await answer(backup.get_by_test_id("chat-inline-confirm-ok").click, "start")
            assert await _wait(lambda: terminal, timeout=35)
            assert len(app_uploads) == 2 and len(browser_runs) == 2, (app_uploads, browser_runs)
            protected = browser_runs[-1]
            assert protected["protected_ticket_present"]
            job = protected["inputs"]
            assert set(job) == {"feature", "model", "image", "region", "prompt", "confirmed"}
            assert job["feature"] == "image_edit" and job["model"] == BACKUP and job["region"] == RECT
            assert job["image"].endswith(" [input]") and job["prompt"] == PROMPT and job["confirmed"] is True
            accepted = decision == "start"
            assert [model for model, _ in mock_ws["submits"]] == ([PRIMARY, BACKUP] if accepted else [PRIMARY])
            assert len(mock_ws["backup_posts"]) == int(accepted)
            backup_prices = [item for item in mock_ws["prices"] if item["model"] == BACKUP]
            if accepted:
                assert terminal[-1].get("status") == "done"
                assert len(mock_ws["uploads"]) == 2 and mock_ws["uploads"][-1]["derived_crop_matches"]
                assert handoff_checks[0]["sealed_source_sha256"] == [digest(SOURCE)]
                assert handoff_checks[1]["crop_sha256"] == digest(EXPECTED_CROP)
                payload = mock_ws["backup_posts"][0]
                assert payload["images"] == [mock_ws["uploads"][-1]["url"]]
                assert not {"image", "mask", "mask_image", "region", "paste"}.intersection(payload)
                assert backup_prices[-1]["input"] == payload
                await expect(images).to_have_count(2)
                results = [await image.get_attribute("src") for image in await images.all()]
                (result_src,) = [src for src in results if "_paste.png" in src]
                loaded = await page.request.get(urljoin(page.url, result_src))
                assert loaded.ok
                output = await loaded.body()
                receipt_diff = diff_receipt(output)
                (out / "local-pasteback.png").write_bytes(output)
                previews = page.locator(".ca-chat__results img")
                await expect(previews).to_have_count(1)
                preview_owner = await previews.first.evaluate("""img => {
                    const rows = Array.from(document.querySelectorAll('.ca-process__row[data-kind="image"]'));
                    const preceding = rows.filter(row => row.compareDocumentPosition(img) & Node.DOCUMENT_POSITION_FOLLOWING);
                    const owner = preceding.at(-1);
                    return {
                        labels: rows.map(row => row.querySelector('[data-testid="auto-model-label"]')?.textContent),
                        failed: rows.map(row => row.dataset.error === 'true'),
                        preceding_count: preceding.length,
                        owner_label: owner?.querySelector('[data-testid="auto-model-label"]')?.textContent,
                        output: img.getAttribute('src'),
                    };
                }""")
                assert preview_owner["preceding_count"] == 2 and "flare" in preview_owner["owner_label"].lower(), preview_owner
                assert preview_owner["failed"] == [True, False], preview_owner
                canvas_src = parse_qs(urlsplit(result_src).query).get("url", [result_src])[0]
                assert preview_owner["output"] == canvas_src, preview_owner
                raw = await page.request.get(urljoin(page.url, canvas_src))
                assert raw.ok
                preview_owner["canvas_view_matches"] = True
                preview_owner["raw_sha256"] = digest(await raw.body())
            else:
                assert terminal[-1].get("status") == "error"
                reapproval = page.get_by_text("已确认的备用型号或价格已失效，未提交、未扣费。请重新报价。", exact=True)
                await expect(reapproval.and_(page.locator(":visible")).first).to_be_visible(timeout=3000)
                await expect(images).to_have_count(1)
                await expect(page.locator(".ca-chat__results img")).to_have_count(0)
                if decision == "reprice":
                    assert backup_prices[-1]["price"] == 0.25
                    assert len(mock_ws["uploads"]) in (1, 2)
                    if len(mock_ws["uploads"]) == 2:
                        assert mock_ws["uploads"][-1]["derived_crop_matches"]
                else:
                    assert len(mock_ws["uploads"]) == 1
                    assert handoff_checks[-1]["step"] == "approved_paste" and handoff_checks[-1]["ok"] is False
            await page.screenshot(path=out / "03-terminal.png", animations="disabled")
            (out / "receipt.json").write_text(json.dumps(receipt(), ensure_ascii=False, indent=2) + "\n")
        except Exception:
            await page.screenshot(path=out / "diagnostic.png", animations="disabled")
            body = (await page.locator("body").inner_text())[-4000:]
            (out / "diagnostic.json").write_text(json.dumps({**receipt(), "page": body}, ensure_ascii=False, indent=2) + "\n")
            raise
        finally:
            await browser.close()
