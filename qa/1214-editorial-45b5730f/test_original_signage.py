"""Verify the full-width Dihua poster with the imported editorial ZIP."""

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
ZIP = ROOT / "dihua-editorial.zip"
assert sha256(ZIP.read_bytes()).hexdigest() == "01725bbf2b8ec531da14566e1de682e8804bb9f6b1739075ae207014ce9029e0"
with ZipFile(ZIP) as bundle:
    assert sorted(bundle.namelist()) == ["SKILL.md", "layout.json"]
    for member in bundle.namelist():
        assert bundle.read(member) == (ROOT / member).read_bytes()
    PLAN = json.loads(bundle.read("layout.json"))
TITLE = "迪化街全幅展陳"
PROJECT = "dihua-original-signage"
REASONS = {
    "control": "The sign detail competes with the architectural silhouette.",
    "editorial": "The larger, uninterrupted photograph keeps the three facades together.",
}
KEYS = ("control", "editorial")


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
    PLAN = json.loads((ROOT.parent / "comfyart-1214-45b5730f-native/layout.json").read_text())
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


async def check_source_layers(page, board, source):
    records = await page.evaluate("""({frame, full, original}) => {
        const ed = window.__caEditor
        const layers = ed.getSortedChildIdsForParent(frame).map(id => ed.getShape(id))
        return {
            originalParent: ed.getShape(original).parentId,
            imageAssets: layers.filter(l => l.type === "image").map(l => l.props.assetId),
            textStyles: layers.filter(l => l.type === 'ca-text').map(({x,y,props:p}) =>
                ({x,y,size:p.size, weight:p.weight, width:p.w, font:p.font, color:p.color})),
            crops: [ed.getShape(full).props.crop],
            photo: {x:ed.getShape(full).x,y:ed.getShape(full).y,width:ed.getShape(full).props.w,height:ed.getShape(full).props.h},
            shapes: layers.filter(l => l.props.kind === "rect").map(({x,y,props:p}) =>
                ({x,y,width:p.w,height:p.h,fill:p.fill})),
            text: layers.filter(layer => layer.type === 'ca-text').map(layer => layer.props.text)
        }
    }""", {**board, "original": source["id"]})
    assert records["originalParent"].startswith("page:")
    assert records["imageAssets"] == [source["asset"]]
    assert records["crops"] == [{"topLeft": {"x": 0, "y": 0}, "bottomRight": {"x": 1, "y": 1}}]
    assert records["photo"] == PLAN["main_photo"]
    assert records["shapes"] == [dict(x=0, y=0, width=1536, height=2048, fill=PLAN["background"]), PLAN["rule"]], records["shapes"]
    assert records["text"] == [entry["text"] for entry in PLAN["text"]]
    for style, entry in zip(records["textStyles"], PLAN["text"], strict=True):
        assert style["size"] == entry["font_size"] and style["font"] == entry["font"]
        assert all(style[key] == entry[key] for key in ("x", "y", "width", "color"))
        assert style["weight"] == entry["font_weight"]
    return records


async def test_original_photo_delivers_the_reviewed_editorial_poster(app_url, local_agent, mock_ws, ws_forward, monkeypatch):
    frozen = json.loads((ARCHIVE / "qa/911-visual-cases/CASES.json").read_text())
    [case] = [row for row in frozen["cases"] if row["issue"] == 1214]
    reference = ROOT.parent / "comfyart-1214-pair-20261213/lovart.png"
    assert digest(reference.read_bytes()) == "a220041d52e114467491223f7e47fd4f126cc29c19ce2a48afb66210f6f0d436"
    assert Image.open(reference).size == (1536, 2048)
    assert reference.with_name("brief-zh.txt").read_text().rstrip("\n") == case["brief"]
    assert reference.with_name("reference.jpg").read_bytes() == (INPUT / PLAN["source"]["name"]).read_bytes()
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
            await import_skill(page, app_url, ROOT / "dihua-editorial.zip")
            await open_project(page, app_url, create=True)
            source = await source_photo(page, original)
            await page.locator(".ca-composer__input").fill(f"/{TITLE}")
            chip = page.get_by_test_id("slash-menu").get_by_role("button", name=TITLE, exact=True)
            await expect(chip).to_be_visible()
            installed = await chip.get_attribute("data-skill")
            assert installed == "dihua-editorial"
            await chip.click()
            read = await tool(page, PROJECT, "skill", {"action": "read", "id": installed, "path": "layout.json"})
            assert read["content"] == (ROOT / "layout.json").read_text()
            package_definition = await tool(page, PROJECT, "skill", {"action": "read", "id": installed})
            assert package_definition["name"] == TITLE
            assert package_definition["instructions"] == (ROOT / "SKILL.md").read_text().split("---", 2)[2].strip()
            observed["instructions_sha256"] = digest(package_definition["instructions"].encode())
            observed["layout_sha256"] = digest(read["content"].encode())
            control = await build_board(page, source, add_detail=True, x=3800)
            candidate = {"size": PLAN["dimensions"]}
            exports = {"control": await export(page, control)}
            width, height = PLAN["dimensions"]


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
                    return tool_reply(step, "export_artboard", export_args(control))
                if step == 9:
                    assert last == exports["control"][0]
                    return tool_reply(step, "export_artboard", export_args(candidate))
                if step == 10:
                    exports["editorial"] = (last, None)
                    return tool_reply(step, "ask_user", {"allow_skip": False, "questions": [{
                        "id": "layout", "prompt": "Compare the two layouts made with the same original photograph.",
                        "reviewed_artboards": True,
                        "options": [{"id": key, "label": label, "image_url": exports[key][0]["url"]}
                                    for key, label in zip(KEYS, ("Sign detail", "Full-width facade"), strict=True)],
                    }]})
                assert step == 11
                answer = json.loads(result(messages))
                assert answer["answers"]["layout"] == {"selected": ["editorial"], "option_reasons": REASONS}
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
            receipt = exports["editorial"][0]
            png = await download(page, receipt["url"])
            assert digest(png) == receipt["sha256"]
            exports["editorial"] = (receipt, png)
            assert exports["control"][0]["sha256"] == "0c5e58b8fd84865fea1a24dd8eee1a84ddbd0ab317be84b85ff5a3a9fcfd6825"
            assert receipt["width"] == 1536 and receipt["height"] == 2048 and receipt["format"] == "png"
            poster = Image.open(BytesIO(png)).convert("RGB")
            assert poster.size == (1536, 2048)
            photo = poster.crop(rectangle(PLAN["main_photo"]))
            assert photo.size == (1536, 1152)
            expected = Image.open(BytesIO(original)).convert("RGB").resize(photo.size, Image.Resampling.LANCZOS)
            error = np.abs(np.asarray(expected).astype("float32") - np.asarray(photo))
            measurements = {
                "main_photo_rgb_sha256": digest(photo.tobytes()),
                "main_photo_mean_absolute_error_vs_lanczos": float(error.mean()),
                "full_asset_crop": True,
                "lovart_output_sha256": digest(reference.read_bytes()),
                "source_jpeg_sha256": digest(original),
            }
            assert error.mean() < 5
            records = await check_source_layers(page, candidate, source)
            (OUT / "poster.png").write_bytes(exports["editorial"][1])
            (OUT / "geometry.json").write_text(json.dumps(measurements, indent=2) + "\n")

            await card.screenshot(path=OUT / "review-options.png", scale="css")
            await controls.nth(1).click()
            dialog = page.get_by_role("dialog", name="Review artboards")
            await dialog.screenshot(path=OUT / "whole-poster-review.png", scale="css")
            await dialog.get_by_role("button", name="1:1", exact=True).click()
            await dialog.get_by_test_id("reviewed-artboard-viewport").evaluate("e => e.scrollTo(287, 111)")
            await dialog.screenshot(path=OUT / "title-1x.png", scale="css")
            await page.keyboard.press("Escape")
            await card.locator(".ca-q__opt").get_by_text("Full-width facade", exact=True).click()
            await card.get_by_text("Option reasons (optional)").click()
            await card.get_by_role("textbox", name="Sign detail").fill(REASONS["control"])
            await card.get_by_role("textbox", name="Full-width facade").fill(REASONS["editorial"])
            await card.locator(".ca-q__submit").click()
            await page.get_by_text("Native poster review saved.", exact=True).wait_for()
            url = sent.url.removesuffix("/send")
            chat_title = json.loads(await download(page, url))["chat"]["title"]
            for _ in range(70):
                project = json.loads(await download(page, f"/api/comfyart/projects/{PROJECT}"))["document"]["store"]
                if candidate["full"] in project and candidate["frame"] in project and source["id"] in project:
                    break
                await page.wait_for_timeout(100)
            else:
                raise AssertionError("Wait for the independent photo and main image layer to be persisted")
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
            selected = {sid: row for sid, row in project.items()
                        if sid in (candidate["frame"], source["asset"], source["id"])
                        or row.get("parentId") == candidate["frame"]}
            assert len(selected) == 10
            (OUT / "native-records.json").write_text(json.dumps(selected, ensure_ascii=False, indent=2) + "\n")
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
            assert observed["delivery"] == exports["editorial"][0]
            assert await download(page, observed["delivery"]["url"]) == exports["editorial"][1]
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
        "app_delivery": observed["delivery"], "chosen_preview": exports["editorial"][0],
        "previous_sign_detail_control": exports["control"][0], "source_sha256": PLAN["source"]["sha256"],
        "source_layer": source, "cold_layers": records, "installed_skill_id": installed,
        "bundle_members": {k: digest((ROOT / k).read_bytes()) for k in ("SKILL.md", "layout.json")},
        "installed_instructions_sha256": observed["instructions_sha256"],
        "installed_layout_sha256": observed["layout_sha256"],
        "reviewer": "scripted local fixture", "live_model": False,
        "skill_bundle_sha256": digest((ROOT / "dihua-editorial.zip").read_bytes()),
        "measurements": measurements,
        "lovart_reference_provenance": "supplied same-brief 1536x2048 PNG, absent in earlier frozen case list", "provider_submissions": 0, "delivery_uploads": 0,
        "actual_spend_usd": 0, "frozen_brief_sha256": digest(case["brief"].encode()),
    }, ensure_ascii=False, indent=2) + "\n")
