"""Run a data-driven editable layout through an imported Skill and the standard Composer."""
from hashlib import sha256
import asyncio
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import parse_qs, urljoin, urlsplit
from zipfile import ZipFile, ZipInfo

from PIL import Image, ImageChops
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward
import test_external_crop as canvas_fixture
from test_e2e_create_entry_650 import _listing


NAME = "Editable Hero Layout QA"
SLUG = "editable-hero-layout-qa"
ATTACHMENT = "layout.json"
DONE = "已保留源图，完成可编辑画板并导出一份 1× PNG。"
ROOT = Path(__file__).parent
SOURCE = Path(os.environ["SONA_PAID"])
OUT = Path(os.environ["PACKAGING_QA_OUT"])
CASE_PATH = Path(os.getenv("SONA_LAYOUT_DATA") or ROOT / ATTACHMENT)
CASE = json.loads(CASE_PATH.read_text())
EXPECTED_PNG = os.getenv("SONA_EXPECTED_HERO_SHA") or "eee4890cd9f6e29320443a85a722f3b897543fb15fd675c56f2dbd860b3d80a1"
WITH_WEIGHT = os.getenv("SONA_WEIGHT_PLAN") == "1"


def skill_zip():
    body = f"""---
name: {NAME}
description: Place a source asset and editable text using a bundled layout.
---

Read the selected skill's {ATTACHMENT} attachment before editing.
Find the original image with get_canvas and keep its image asset unchanged.
Use create_frame, add_shape, place_image and add_text to build the separate artboard described by the layout.
Keep all raster content in the image object and create native text with the layout's values.
Use export_artboard to deliver the exact-size 1× PNG and focus the new artboard.
Do not call a paid tool.
"""
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for suffix, data in (("SKILL.md", body.encode()), (ATTACHMENT, CASE_PATH.read_bytes())):
            member = ZipInfo(f"{SLUG}/{suffix}", (2026, 12, 9, 0, 0, 0))
            archive.writestr(member, data)
    return buffer.getvalue()


class EditableLayoutReplay:
    def __init__(self):
        self.phase = "selection"
        self.calls = []
        self.layout_pages = []
        self.layout_read_chars = 0

    def emit(self, phase, *tools):
        reply = shared._calls(*tools)
        messages = reply["choices"][0]["message"]["tool_calls"]
        for call, (name, args) in zip(messages, tools, strict=True):
            self.calls.append({"name": name, "arguments": args})
            call["id"] = f"editable-layout-{len(self.calls)}"
        self.phase = phase
        return reply

    def respond(self, messages):
        get = shared._last_tool_json
        if self.phase == "selection":
            prompt = shared._messages_text([m for m in messages if m.get("role") == "user"])
            match = re.search(r"with action='read' and (id|name)=(?:'([^']+)'|\"([^\"]+)\")", prompt)
            assert match
            field, single, double = match.groups()
            return self.emit("definition", ("skill", {"action": "read", field: single or double}))
        if self.phase == "definition":
            definition = get(messages, "instructions")
            self.skill = definition["id"]
            assert ATTACHMENT in definition["files"]
            return self.emit("layout", ("skill", {"action": "read", "id": self.skill, "path": ATTACHMENT}))
        if self.phase == "layout":
            attachment = get(messages, "content")
            assert attachment["id"] == self.skill and attachment["path"] == ATTACHMENT
            assert attachment["offset"] == self.layout_read_chars
            self.layout_pages.append(attachment["content"])
            self.layout_read_chars += len(attachment["content"])
            if attachment["has_more"]:
                assert self.layout_read_chars == attachment["next_offset"] < attachment["total_chars"]
                return self.emit("layout", ("skill", {"action": "read", "id": self.skill,
                                  "path": ATTACHMENT, "offset": attachment["next_offset"]}))
            assert self.layout_read_chars == attachment["total_chars"]
            self.layout = json.loads("".join(self.layout_pages))
            return self.emit("canvas", ("get_canvas", {}))
        if self.phase == "canvas":
            [source] = [x for x in get(messages, "shapes")["shapes"] if x["type"] == "image"]
            self.source = source["id"]
            self.source_size = [int(v) for v in source["pixels"].split("x")]
            w, h = self.layout["size"]
            return self.emit("background", ("create_frame", {"name": self.layout["name"],
                "x": source["x"] + source["width"] + 430, "y": source["y"], "width": w, "height": h}))
        if self.phase == "background":
            self.frame = get(messages, "id")["id"]
            shapes = []
            for (x, y, w, h), color in self.layout["shapes"]:
                shapes.append(("add_shape", {"kind": "rect", "frame": self.frame, "x": x, "y": y,
                                             "width": w, "height": h, "fill": self.layout["colors"][color]}))
            return self.emit("image", *shapes)
        if self.phase == "image":
            x, y, w, h = self.layout["photo"]
            sw, sh = self.source_size
            left, top, right, bottom = self.layout["crop"]
            return self.emit("after-image", ("place_image", {"id": self.source, "frame": self.frame,
                "x": x, "y": y, "width": w, "height": h,
                "crop": {"left": left/sw, "top": top/sh, "right": right/sw, "bottom": bottom/sh}}))
        if self.phase == "after-image":
            self.image = get(messages, "id")["id"]
            overlays = self.layout.get("overlays", [])
            if overlays:
                return self.emit("text", *(("add_shape", {**args, "frame": self.frame}) for args in overlays))
            self.phase = "text"
        if self.phase == "text":
            self.text_tools = []
            for copy, x, y, width, size, weight, color, _ in self.layout["text"].values():
                self.text_tools.append(("add_text", {"frame": self.frame, "text": copy, "x": x, "y": y,
                    "width": width, "font_size": size, "font_weight": weight,
                    "font": "Noto Sans CJK SC", "color": self.layout["colors"][color]}))
            return self.emit("more-text", *self.text_tools[:8])
        if self.phase == "more-text":
            return self.emit("last-text", *self.text_tools[8:16])
        if self.phase == "last-text":
            return self.emit("export", *self.text_tools[16:])
        if self.phase == "export":
            w, h = self.layout["size"]
            return self.emit("focus", ("export_artboard", {"id": self.frame, "width": w, "height": h}))
        if self.phase == "focus":
            self.artifact = get(messages, "sha256")
            assert self.artifact["status"] == "done" and self.artifact["id"] == self.frame
            return self.emit("done", ("focus", {"ids": [self.frame]}))
        assert self.phase in ("done", "closed")
        self.phase = "closed"
        return shared._reply(DONE)


@pytest.fixture(autouse=True)
def config(monkeypatch, fresh_user_dir):
    monkeypatch.setattr(shared, "Script", EditableLayoutReplay, raising=False)
    shared.write_settings(**{"bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
        "llm_mode": "official", "llm_provider": "deepseek", "agent-credits-usd": 2.0, "memory-enabled": False,
        "proactive-memory": False, "proactive-skills": False, "proactive-review": False})


async def test_imported_layout_builds_same_editable_hero(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    planner, requests, blocked = scripted_llm
    source_bytes = SOURCE.read_bytes()
    assert sha256(source_bytes).hexdigest() == CASE["source_sha256"]
    with Image.open(SOURCE) as im:
        source_dimensions = list(im.size)
    package = skill_zip()
    (OUT / "editable-hero-layout.zip").write_bytes(package)
    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1512, "height": 1000}, locale="zh-CN",
                                            service_workers="block", accept_downloads=True)
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        await page.route("**/api/userdata?dir=*", _listing)
        try:
            await page.goto(local_app)
            await page.get_by_test_id("rail-skills").click()
            await page.get_by_test_id("skills-create-menu").click()
            await page.get_by_test_id("skills-import").click()
            await page.get_by_test_id("skill-import-zip-input").set_input_files({
                "name": "editable-hero-layout.zip", "mimeType": "application/zip", "buffer": package})
            await page.get_by_test_id("skill-import-dialog").wait_for(state="detached", timeout=15000)
            await page.keyboard.press("Escape")
            card = page.get_by_test_id("skills-group-yours").locator(f'[data-testid="skills-wall-card"][data-skill="{SLUG}"]')
            await card.get_by_role("heading", name=NAME).click()
            await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(NAME)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
            await page.locator(".ca-dock input[type=file][accept*=image]").set_input_files(str(SOURCE))
            await page.wait_for_function(r"""() => window.__caEditor.getCurrentPageShapes().some(s =>
                s.type === 'image' && /\/view\?/.test(window.__caEditor.getAsset(s.props.assetId)?.props.src || ''))""")
            before = await page.evaluate("""() => {
                const e=window.__caEditor, s=e.getCurrentPageShapes().find(s=>s.type === 'image');
                return {shape:s, asset:e.getAsset(s.props.assetId)};
            }""")
            composer = page.locator(".ca-composer__input")
            await composer.fill("用所选外部 Skill 和现有商品图完成原生可编辑首屏。保留原件，并导出 1× PNG。")
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            submitted = (await sent.value).request.post_data_json
            assert await shared._wait(lambda: planner.phase == "closed", timeout=70)
            await page.get_by_text(DONE, exact=True).wait_for()
            assert submitted["skill_id"] == planner.skill == SLUG
            assert planner.layout == CASE and planner.source == before["shape"]["id"]
            assert planner.source_size == source_dimensions
            png_sha = planner.artifact["sha256"] if EXPECTED_PNG == "observe" else EXPECTED_PNG
            monkeypatch.setattr(canvas_fixture, "PUBLISHED_CROP_SHA", png_sha)
            png = await canvas_fixture.mcp_png(page, planner.artifact, planner.frame, CASE["size"])
            (OUT / "composer-editable-hero.png").write_bytes(png)
            await page.screenshot(path=OUT/"editable-composer-delivered.jpg", type="jpeg", quality=91,
                                  mask=[page.get_by_test_id("ws-balance")])
            project = parse_qs(urlsplit(page.url).query)["project"][0]
            store_url = urljoin(page.url, f"/api/comfyart/projects/{project}")
            ids = [planner.source, planner.frame, planner.image]
            saved = await canvas_fixture.wait_saved(page, store_url, ids, canvas_fixture.frame_delivery(planner.artifact))
            rendered_text = {i: s["props"]["text"] for i, s in saved.items()
                              if s.get("parentId") == planner.frame and s.get("type") == "ca-text"}
            assert sorted(rendered_text.values()) == sorted(row[0] for row in CASE["text"].values())
            assert saved[planner.image]["props"]["assetId"] == before["asset"]["id"]
            assert saved[planner.source] == before["shape"]
            gradients = {i: s["props"] for i, s in saved.items() if s.get("parentId") == planner.frame
                         and s.get("type") == "ca-shape" and s["props"].get("fillType") == "linear"}
            assert len(gradients) == len(CASE.get("overlays", []))
            assert sorted((g["angle"], g["stops"][0]["color"], g["stops"][-1]["color"]) for g in gradients.values()) == \
                   sorted((s["gradient"]["angle"], s["gradient"]["stops"][0]["color"], s["gradient"]["stops"][-1]["color"]) for s in CASE.get("overlays", []))
            ids.extend(rendered_text)
            ids.extend(gradients)
            await canvas_fixture.reopen_project(page, local_app + f"?project={project}", ws_forward, ids)
            reopened = await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id))", ids)
            def stable_record(shape):
                if shape["type"] != "ca-text":
                    return shape
                # The editor remeasures text box height with the loaded font on reopen.
                return {**shape, "props": {k: v for k, v in shape["props"].items() if k != "h"}}

            assert [stable_record(item) for item in reopened] == [stable_record(saved[item]) for item in ids]
            weights = {s["props"]["text"]: s["props"]["weight"] for s in reopened if s["type"] == "ca-text"}
            assert weights == {spec[0]: spec[5] if WITH_WEIGHT else 400 for spec in CASE["text"].values()}
            edit_box = None
            if edit := CASE.get("edit_check"):
                original_text = CASE["text"][edit["field"]][0]
                [text_id] = [key for key, text in rendered_text.items() if text == original_text]
                endpoint = urljoin(page.url, f"/api/comfyart/mcp?project={project}")
                reopen_url = local_app + f"?project={project}"

                async def change_and_reopen(text):
                    response = await page.request.post(endpoint, data={"jsonrpc": "2.0", "id": "edit-proof",
                        "method": "tools/call", "params": {"name": "update_shapes",
                        "arguments": {"updates": [{"id": text_id, "text": text}]}}})
                    assert response.ok and not (await response.json())["result"]["isError"]
                    async with asyncio.timeout(15):
                        while True:
                            stored = await page.request.get(store_url)
                            shapes = (await stored.json())["document"]["store"]
                            if shapes.get(text_id, {}).get("props", {}).get("text") == text:
                                break
                            await asyncio.sleep(0.1)
                    await canvas_fixture.reopen_project(page, reopen_url, ws_forward, ids)
                    assert await page.evaluate("id => window.__caEditor.getShape(id).props.text", text_id) == text

                await change_and_reopen(edit["replacement"])
                w, h = CASE["size"]
                edited, _ = await canvas_fixture.public_export(page, endpoint, {"id": planner.frame, "width": w, "height": h})
                response = await page.request.get(canvas_fixture.view_link(page.url, edited["url"]))
                edited_bytes = await response.body()
                assert response.ok and sha256(edited_bytes).hexdigest() == edited["sha256"]
                with Image.open(BytesIO(png)) as before_edit, Image.open(BytesIO(edited_bytes)) as after_edit:
                    edit_box = ImageChops.difference(before_edit.convert("RGB"), after_edit.convert("RGB")).getbbox()
                left, top, right, bottom = edit["bounds"]
                assert edit_box and left <= edit_box[0] < edit_box[2] <= right and top <= edit_box[1] < edit_box[3] <= bottom
                await change_and_reopen(original_text)
            ui, _ = await canvas_fixture.ui_png(page, planner.frame, CASE["size"], "toolbar-reopened")
            assert png == ui
            asset_url = canvas_fixture.view_link(page.url, before["asset"]["props"]["src"])
            passed = await page.request.get(asset_url)
            assert passed.ok and await passed.body() == source_bytes
            await page.evaluate("id => { const e = window.__caEditor; e.zoomToBounds(e.getShapePageBounds(id), {animation: {duration:0}}); e.selectNone() }", planner.frame)
            await page.screenshot(path=OUT/"editable-composer-reopened.jpg", type="jpeg", quality=90,
                                  mask=[page.get_by_test_id("ws-balance")])
            assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"] or blocked)
            shared.save("receipt.json", {"pins": json.loads((OUT/"pins.json").read_text()), "skill_id": planner.skill,
                "zip_sha256": sha256(package).hexdigest(), "layout_sha256": sha256(CASE_PATH.read_bytes()).hexdigest(),
                "source_sha256": CASE["source_sha256"], "canvas_export_sha256": png_sha,
                "editable_text_layers_after_reopen": len(rendered_text), "stable_shape_fields_after_reopen": True,
                "rendered_text_weights": sorted(set(weights.values())),
                "editable_gradient_shapes_after_reopen": len(gradients),
                "layout_pages_read": len(planner.layout_pages),
                "localized_edit_persisted_and_restored": edit_box,
                "mcp_and_reopened_toolbar_bytes_match": True, "source_bytes_retained": True, "planner_is_scripted": True,
                "planning_calls": len(requests), "shared_tool_calls": planner.calls, "supplier_quotes": 0,
                "supplier_uploads": 0, "supplier_submits": 0, "external_cost_usd": 0})
        except Exception:
            shared.save("diagnostic.json", {"phase": planner.phase, "calls": planner.calls, "requests": requests})
            raise
        finally:
            await browser.close()
