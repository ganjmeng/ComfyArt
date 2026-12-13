"""Replay the Dihua Street poster with an original-photo sign inset."""

from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile
import os
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import numpy as np
from PIL import Image
from playwright.async_api import async_playwright, expect

from ComfyArt.api import bot_asks, mcp_commands, providers
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_a_class_fullapp_e2e_911 import _bind_open_project, _reply, local_agent  # noqa: F401
from test_carton_native_replay import download, export_args, import_skill, result, tool, tool_reply
from test_crt_browser_panel import local_page
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_reviewed_artboard_live import crop, send
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401
from test_type_hierarchy import CHROMIUM


ROOT = Path(__file__).resolve().parent
OUT = Path(os.environ["COMFYART_CARTON_OUT"])
ARCHIVE = Path(os.environ["COMFYART_CRT_ARCHIVE"])
INPUT = ARCHIVE / "qa/911-identity-case-inputs/yingzao"
ZIP = ROOT / "dihua-layout-study.zip"
assert sha256(ZIP.read_bytes()).hexdigest() == "48a2db5152a26542bcf78d1938928f13ac2d9ad58562f5220f77e5e1769471be"
with ZipFile(ZIP) as bundle:
    assert sorted(bundle.namelist()) == ["SKILL.md", "layout.json"]
    for member in bundle.namelist():
        assert bundle.read(member) == (ROOT / member).read_bytes()
    PLAN = json.loads(bundle.read("layout.json"))
TITLE = "迪化街原照展陳"
PROJECT = "dihua-original-signage"
REASONS = {
    "whole": "The facade is intact, while the photographed blue sign is small on a phone.",
    "inset": "The full facade remains in place and the original sign can be inspected separately.",
}
KEYS = ("whole", "inset")


def digest(data):
    return sha256(data).hexdigest()


def rectangle(rect):
    return rect["x"], rect["y"], rect["x"] + rect["width"], rect["y"] + rect["height"]


async def open_project(page, url, *, create=False):
    await page.goto(url + f"?project={PROJECT}" + ("&new=1" if create else ""))
    await page.wait_for_function("() => !!window.__caEditor && !new URL(location.href).searchParams.has('new')")
    assert (await _bind_open_project(page))[0] == PROJECT


async def ready(page, frame):
    await tool(page, PROJECT, "focus", {"ids": [frame]})
    await page.evaluate("""async () => {
      await document.fonts.ready
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    }""")


async def export(page, board):
    receipt = await tool(page, PROJECT, "export_artboard", export_args(board))
    png = await download(page, receipt["url"])
    assert digest(png) == receipt["sha256"]
    return receipt, png


async def source_photo(page, original):
    source = PLAN["source"]
    await page.get_by_test_id("project-reference-toggle").click()
    shelf = page.get_by_test_id("project-references")
    await shelf.get_by_test_id("project-reference-file").set_input_files({
        "name": source["name"], "mimeType": "image/jpeg", "buffer": original,
    })
    card = shelf.get_by_test_id("project-reference-card").filter(has_text=source["name"])
    await expect(card).to_be_visible()
    await card.get_by_test_id("project-reference-attach").click()
    await page.locator('[data-testid="composer-capsule"][data-loose]').get_by_test_id("user-ref-chip").wait_for()
    await card.get_by_test_id("project-reference-menu").click()
    await page.get_by_role("button", name="Place on canvas", exact=True).click()
    row = await page.wait_for_function("""name => {
        const ed = window.__caEditor
        for (const shape of ed.getCurrentPageShapes()) {
          if (shape.type !== 'image') continue
          const asset = ed.getAsset(shape.props.assetId)
          if (asset?.props.name === name) return {
            id: shape.id, asset: asset.id, url: asset.props.src, width: asset.props.w, height: asset.props.h,
          }
        }
    }""", arg=source["name"])
    selected = await row.json_value()
    assert [selected["width"], selected["height"]] == source["dimensions"]
    assert await download(page, selected["url"]) == original
    return selected


async def build_board(page, source, *, add_detail, x):
    width, height = PLAN["dimensions"]
    new = await tool(page, PROJECT, "create_frame", {
        "name": PLAN["artboard_name"], "width": width, "height": height, "x": x, "y": 0,
    })
    frame = new["id"]
    await tool(page, PROJECT, "add_shape", {
        "kind": "rect", "frame": frame, "x": 0, "y": 0, "width": width, "height": height,
        "fill": PLAN["background"],
    })
    full = (await tool(page, PROJECT, "place_image", {
        "id": source["id"], "frame": frame, **PLAN["main_photo"],
        "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1},
    }))["id"]
    await tool(page, PROJECT, "add_shape", {"kind": "rect", "frame": frame, **PLAN["rule"]})
    for index, text in enumerate(PLAN["text"]):
        props = dict(text)
        if index == 3 and not add_detail:
            props["width"] = PLAN["main_photo"]["width"]
        await tool(page, PROJECT, "add_text", {"frame": frame, "align": "left", **props})
    detail = None
    if add_detail:
        view = PLAN["detail"]
        detail = (await tool(page, PROJECT, "place_image", {
            "id": source["id"], "frame": frame, **view["target"],
            "crop": crop(view["source_xyxy"], PLAN["source"]["dimensions"]),
        }))["id"]
    await ready(page, frame)
    return {"frame": frame, "size": [width, height], "full": full, "detail": detail}


def visual_checks(control, candidate):
    before, after = (np.asarray(Image.open(BytesIO(image)).convert("RGB")) for image in (control, candidate))
    changed = np.any(before != after, axis=2)
    x0, y0, x1, y1 = rectangle(PLAN["detail"]["target"])
    allowed = np.zeros(changed.shape, dtype=bool)
    allowed[y0:y1, x0:x1] = True
    assert not np.any(changed[~allowed])
    assert changed[allowed].mean() > .97
    x0, y0, x1, y1 = rectangle(PLAN["main_photo"])
    assert np.array_equal(before[y0:y1, x0:x1], after[y0:y1, x0:x1])
    plaque = PLAN["detail"]["blue_sign_source_xyxy"]
    plaque_width = plaque[2] - plaque[0]
    source_width = PLAN["source"]["dimensions"][0]
    detail_width = PLAN["detail"]["source_xyxy"][2] - PLAN["detail"]["source_xyxy"][0]
    scale = 384 / PLAN["dimensions"][0]
    return {
        "altered_pixels": int(changed.sum()), "pixels_changed_outside_inset": 0, "main_photo_changed_pixels": 0,
        "blue_sign_width_at_384": {
            "main_photo": round(plaque_width * PLAN["main_photo"]["width"] / source_width * scale, 2),
            "inset": round(plaque_width * PLAN["detail"]["target"]["width"] / detail_width * scale, 2),
        },
    }


async def check_source_layers(page, board, source):
    records = await page.evaluate("""({frame, full, detail, original}) => {
        const ed = window.__caEditor
        const layers = ed.getSortedChildIdsForParent(frame).map(id => ed.getShape(id))
        return {
            originalParent: ed.getShape(original).parentId,
            imageAssets: [full, detail].map(id => ed.getShape(id).props.assetId),
            textStyles: layers.filter(l => l.type === 'ca-text').map(({x,y,props:p}) =>
                ({x,y,size:p.size, weight:p.weight, width:p.w, font:p.font, color:p.color})),
            crops: [full, detail].map(id => ed.getShape(id).props.crop),
            text: layers.filter(layer => layer.type === 'ca-text').map(layer => layer.props.text)
        }
    }""", {**board, "original": source["id"]})
    assert records["originalParent"].startswith("page:")
    assert records["imageAssets"] == [source["asset"], source["asset"]]
    assert records["text"] == [entry["text"] for entry in PLAN["text"]]
    for style, entry in zip(records["textStyles"], PLAN["text"], strict=True):
        assert style["size"] == entry["font_size"] and style["font"] == entry["font"]
        assert all(style[key] == entry[key] for key in ("x", "y", "width", "color"))
    assert records["textStyles"][1]["weight"] == 700
    return records


async def test_original_photo_inset_delivers_the_reviewed_native_poster(app_url, local_agent, mock_ws, ws_forward, monkeypatch):
    frozen = json.loads((ARCHIVE / "qa/911-visual-cases/CASES.json").read_text())
    [case] = [row for row in frozen["cases"] if row["issue"] == 1214]
    assert case["left"] is None
    assert all(entry["text"].replace("\n", "") in case["brief"] for entry in PLAN["text"])
    original = (INPUT / PLAN["source"]["name"]).read_bytes()
    assert digest(original) == PLAN["source"]["sha256"]
    provider, state = local_agent
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(provider, "_mcp_headers", providers.AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(provider, "_mcp_call_tool", LocalLlmProvider._mcp_call_tool.__get__(provider))
    scripted = provider._request_json

    async def local_request(session, method, url, *, headers, json_body=None, timeout=120):
        endpoint = urlsplit(url)
        if endpoint.path != "/comfyart/mcp":
            assert endpoint.hostname == "fake-llm"
            return await scripted(session, method, url, headers=headers, json_body=json_body, timeout=timeout)
        target = urljoin(app_url, f"{endpoint.path}?{endpoint.query}")
        async with session.post(target, headers=headers, json=json_body, timeout=timeout) as response:
            assert response.ok
            return await response.json()

    monkeypatch.setattr(provider, "_request_json", local_request)
    observed = {}
    async with async_playwright() as render:
        browser = await render.chromium.launch(**CHROMIUM)
        try:
            page = await local_page(browser, app_url, ws_forward)
            await import_skill(page, app_url, ROOT / "dihua-layout-study.zip")
            await open_project(page, app_url, create=True)
            source = await source_photo(page, original)
            await page.locator(".ca-composer__input").fill(f"/{TITLE}")
            chip = page.get_by_test_id("slash-menu").get_by_role("button", name=TITLE, exact=True)
            await expect(chip).to_be_visible()
            installed = await chip.get_attribute("data-skill")
            assert installed == "dihua-layout-study"
            await chip.click()
            read = await tool(page, PROJECT, "skill", {"action": "read", "id": installed, "path": "layout.json"})
            assert json.loads(read["content"]) == PLAN
            control = await build_board(page, source, add_detail=False, x=3800)
            candidate = {"size": PLAN["dimensions"]}
            exports = {"whole": await export(page, control)}
            width, height = PLAN["dimensions"]
            view = PLAN["detail"]

            def ask(messages, step):
                if step:
                    print("Completed", step, result(messages)[:120], flush=True)
                if step == 0:
                    return tool_reply(step, "create_frame", {
                        "name": PLAN["artboard_name"], "width": width, "height": height, "x": 5800, "y": 0,
                    })
                last = json.loads(result(messages))
                if step == 1:
                    candidate["frame"] = last["id"]
                frame = candidate["frame"]
                if step == 1:
                    return tool_reply(step, "add_shape", {"kind": "rect", "frame": frame,
                        "x": 0, "y": 0, "width": width, "height": height, "fill": PLAN["background"]})
                if step == 2:
                    return tool_reply(step, "place_image", {"id": source["id"], "frame": frame,
                        **PLAN["main_photo"], "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1}})
                if step == 3:
                    candidate["full"] = last["id"]
                    return tool_reply(step, "add_shape", {"kind": "rect", "frame": frame, **PLAN["rule"]})
                if 4 <= step <= 7:
                    return tool_reply(step, "add_text", {"frame": frame, "align": "left", **PLAN["text"][step - 4]})
                if step == 8:
                    return tool_reply(step, "place_image", {"id": source["id"], "frame": frame,
                        **view["target"], "crop": crop(view["source_xyxy"], PLAN["source"]["dimensions"])})
                if step == 9:
                    candidate["detail"] = last["id"]
                    return tool_reply(step, "export_artboard", export_args(control))
                if step == 10:
                    assert last == exports["whole"][0]
                    return tool_reply(step, "export_artboard", export_args(candidate))
                if step == 11:
                    exports["inset"] = (last, None)
                    return tool_reply(step, "ask_user", {"allow_skip": False, "questions": [{
                        "id": "layout", "prompt": "Review the unchanged original facade and the sign detail.",
                        "reviewed_artboards": True,
                        "options": [{"id": key, "label": label, "image_url": exports[key][0]["url"]}
                                    for key, label in zip(KEYS, ("Whole photograph", "Original blue sign inset"), strict=True)],
                    }]})
                assert step == 12
                answer = json.loads(result(messages))
                assert answer["answers"]["layout"] == {"selected": ["inset"], "option_reasons": REASONS}
                assert answer["reviewed_artboard_frame_id"] == candidate["frame"]
                observed["binding"] = answer["reviewed_artboard"]
                return _reply("Native poster review saved.")

            state["respond"] = ask
            sent = await send(page, case["brief"])
            request = sent.request.post_data_json
            assert [ref["src"] for ref in request["refs"]] == [source["url"]]
            assert request["skill_id"] == installed
            card = page.get_by_test_id("question-dock").locator(".ca-q")
            controls = card.get_by_test_id("inspect-reviewed-artboard")
            try:
                await expect(controls).to_have_count(2, timeout=15000)
            except AssertionError:
                print((await page.locator('body').inner_text())[-1600:])
                raise
            receipt = exports["inset"][0]
            png = await download(page, receipt["url"])
            assert digest(png) == receipt["sha256"]
            exports["inset"] = (receipt, png)
            historic = (ROOT.parent / 'comfyart-1214-original-signage/release/whole.png').read_bytes()
            assert digest(historic) == PLAN["existing_poster_sha256"]
            assert exports["inset"][0]["width"] == 1536 and exports["inset"][0]["height"] == 2048
            assert Image.open(BytesIO(exports["inset"][1])).size == (1536, 2048)
            roi = rectangle(PLAN["main_photo"])
            def pixels(blob):
                return Image.open(BytesIO(blob)).convert("RGB").crop(roi).tobytes()
            assert pixels(historic) == pixels(exports["inset"][1])
            measurements = visual_checks(exports["whole"][1], exports["inset"][1])
            measurements["historical_main_photo_changed_pixels"] = 0
            measurements["main_photo_rgb_sha256"] = digest(pixels(historic))
            records = await check_source_layers(page, candidate, source)
            (OUT / "inset.png").write_bytes(exports["inset"][1])
            (OUT / "geometry.json").write_text(json.dumps(measurements, indent=2) + "\n")

            await card.screenshot(path=OUT / "review-options.png", scale="css")
            await controls.nth(1).click()
            dialog = page.get_by_role("dialog", name="Review artboards")
            await dialog.screenshot(path=OUT / "whole-poster-review.png", scale="css")
            await dialog.get_by_role("button", name="1:1", exact=True).click()
            await dialog.get_by_test_id("reviewed-artboard-viewport").evaluate("e => e.scrollTo(575, 1245)")
            await dialog.screenshot(path=OUT / "blue-sign-1x.png", scale="css")
            await page.keyboard.press("Escape")
            await card.locator(".ca-q__opt").get_by_text("Original blue sign inset", exact=True).click()
            await card.get_by_text("Option reasons (optional)").click()
            await card.get_by_role("textbox", name="Whole photograph").fill(REASONS["whole"])
            await card.get_by_role("textbox", name="Original blue sign inset").fill(REASONS["inset"])
            await card.locator(".ca-q__submit").click()
            await page.get_by_text("Native poster review saved.", exact=True).wait_for()
            url = sent.url.removesuffix("/send")
            chat_title = json.loads(await download(page, url))["chat"]["title"]
            for _ in range(70):
                project = json.loads(await download(page, f"/api/comfyart/projects/{PROJECT}"))["document"]["store"]
                if candidate["detail"] in project and candidate["frame"] in project and source["id"] in project:
                    break
                await page.wait_for_timeout(100)
            else:
                raise AssertionError("Wait for the independent photo and detail layer to be persisted")
        except BaseException:
            for pending in list(bot_asks.PENDING.values()):
                if pending.chat_id == state.get("chat"):
                    bot_asks.resolve_ask(pending.id, "cancelled")
            raise
        finally:
            await browser.close()

        ws_forward.clear()
        mcp_commands._pages.clear()
        cold = await render.chromium.launch(**CHROMIUM)
        try:
            page = await local_page(cold, app_url, ws_forward)
            await open_project(page, app_url)
            await ready(page, candidate["frame"])
            assert await check_source_layers(page, candidate, source) == records
            assert await download(page, source["url"]) == original
            await page.get_by_title("Chat History", exact=True).click()
            await page.locator(".ca-history__item").filter(has_text=chat_title).click()
            for reason in REASONS.values():
                await expect(page.get_by_test_id("ask-answer-bubble")).to_contain_text(reason)
            uploads = []
            page.on("request", lambda request: uploads.append(request.url)
                    if request.method == "POST" and urlsplit(request.url).path == "/api/upload/image" else None)

            def deliver(messages, step):
                if step == 0:
                    return tool_reply(step, "export_artboard", {
                        **export_args(candidate), "reviewed_artboard": observed["binding"],
                    })
                assert step == 1
                observed["delivery"] = json.loads(result(messages))
                return _reply("The approved poster is ready.")

            state["respond"], state["n"] = deliver, 0
            await send(page, "Deliver the selected original-photo poster.")
            await page.get_by_text("The approved poster is ready.", exact=True).wait_for()
            assert observed["delivery"] == exports["inset"][0]
            assert await download(page, observed["delivery"]["url"]) == exports["inset"][1]
            assert not uploads and not mock_ws["quotes"] and not mock_ws["submits"]
            assert await page.get_by_text("Goal check failed", exact=False).count() == 0
            assert await page.locator('.ca-chat__notice[data-level="error"]').count() == 0
            await page.screenshot(path=OUT / "reopened-poster.png", scale="css")
            mobile = await cold.new_page(viewport={"width": 384, "height": 512}, device_scale_factor=1)
            url = urljoin(page.url, observed["delivery"]["url"])
            await mobile.goto(url)
            await mobile.locator("img").evaluate("""async img => {
                await img.decode(); document.body.style.margin = '0';
                img.style.cssText = 'display:block;width:384px;height:512px';
            }""")
            await mobile.screenshot(path=OUT / "poster-384.png", scale="css")
        finally:
            await cold.close()

    (OUT / "receipt.json").write_text(json.dumps({
        "app_delivery": observed["delivery"], "chosen_preview": exports["inset"][0],
        "matched_no_detail_control": exports["whole"][0], "source_sha256": PLAN["source"]["sha256"],
        "source_layer": source, "cold_layers": records, "installed_skill_id": installed,
        "bundle_members": {k: digest((ROOT / k).read_bytes()) for k in ("SKILL.md", "layout.json")},
        "reviewer": "scripted local fixture", "live_model": False,
        "skill_bundle_sha256": digest((ROOT / "dihua-layout-study.zip").read_bytes()),
        "measurements": measurements, "paid_supplier_artifact": "6edf768a9c623cd0a02ab03d8f20430cf2f9142eb86967809e78965c91c92e6d",
        "lovart_same_brief_confirmed": False, "provider_submissions": 0, "delivery_uploads": 0,
        "actual_spend_usd": 0, "frozen_brief_sha256": digest(case["brief"].encode()),
    }, ensure_ascii=False, indent=2) + "\n")
