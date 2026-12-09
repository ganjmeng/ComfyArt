"""Check the installed ZIP uses the real Composer, native canvas and export revision."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import urljoin
from zipfile import ZipFile, ZipInfo

from PIL import Image, ImageChops
from playwright.async_api import async_playwright, expect

from ComfyArt.api import mcp_commands
from conftest import write_settings
from native_canvas import raw_download, upload_original
from test_a_class_fullapp_e2e_911 import (
    _bind_open_project, _calls, _last_tool_json, _messages_text, _reply, local_agent, ws_forward,
)
from test_e2e_comment_edit import app_url, mock_ws
from test_e2e_create_entry_650 import _listing

SLUG = "editable-local-title-qa"
TITLE = "原生局部标题复排 QA"
ATTACHMENT = "layout.json"
COMPLETE = "标题已复排并导出一张原生 PNG。"
SKILL = f"""---
name: {TITLE}
description: Reflow a title inside a localized patch of a supplied artboard image.
---

Read the {ATTACHMENT} attachment. Identify both supplied image layers with get_canvas and make a new artboard.
Use place_image for the source artwork and the local background patch at the specified coordinates.
Add the exact lines from the attachment as native editable text. Preserve the source assets.
Use export_artboard to deliver the specified-size PNG. Verify the current artboard export revision.
Use canvas tools only. Do not call any image provider.
"""


def write_zip(path, spec):
    with ZipFile(path, "w") as archive:
        archive.writestr(ZipInfo(f"{SLUG}/SKILL.md"), SKILL)
        archive.writestr(ZipInfo(f"{SLUG}/{ATTACHMENT}"), json.dumps(spec, ensure_ascii=False))


def unique_image(shapes, width, height):
    [shape] = [s for s in shapes if s.get("type") == "image" and s.get("pixels") == f"{width}x{height}"]
    return shape["id"]


class TitlePlanner:
    def __init__(self):
        self.phase = "select"
        self.calls = []
        self.layer = 0

    def call(self, name, params, phase):
        self.calls.append({"tool": name, "arguments": params})
        self.phase = phase
        reply = _calls((name, params))
        reply["choices"][0]["message"]["tool_calls"][0]["id"] = f"title-tool-{len(self.calls)}"
        return reply

    def respond(self, messages, _index):
        if self.phase == "select":
            prompt = _messages_text([m for m in messages if m.get("role") == "user"])
            assert SLUG in prompt or TITLE in prompt
            return self.call("skill", {"action": "read", "id": SLUG}, "definition")
        if self.phase == "definition":
            definition = _last_tool_json(messages, "instructions")
            assert definition["id"] == SLUG and ATTACHMENT in definition["instructions"]
            return self.call("skill", {"action": "read", "id": SLUG, "path": ATTACHMENT}, "attachment")
        if self.phase == "attachment":
            attachment = _last_tool_json(messages, "content")
            assert attachment["id"] == SLUG and attachment["path"] == ATTACHMENT
            self.recipe = json.loads(attachment["content"])
            return self.call("get_canvas", {}, "layout")
        if self.phase == "layout":
            shapes = _last_tool_json(messages, "shapes")["shapes"]
            frame = self.recipe["frame"]
            self.source = unique_image(shapes, frame["width"], frame["height"])
            self.patch = unique_image(shapes, *self.recipe["patch_pixels"])
            return self.call("create_frame", frame, "frame")
        if self.phase == "frame":
            self.frame = _last_tool_json(messages, "id")["id"]
            frame = self.recipe["frame"]
            return self.place(self.source, {"x": 0, "y": 0, "width": frame["width"], "height": frame["height"]}, "source")
        if self.phase == "source":
            return self.place(self.patch, self.recipe["patch"], "text")
        if self.phase == "text" and self.layer < len(self.recipe["title_layers"]):
            params = self.recipe["title_layers"][self.layer]
            self.layer += 1
            return self.call("add_text", {**params, "frame": self.frame}, "text")
        if self.phase == "text":
            dims = self.recipe["frame"]
            return self.call("export_artboard", {"id": self.frame, "width": dims["width"], "height": dims["height"]}, "export")
        if self.phase == "export":
            self.export = _last_tool_json(messages, "sha256")
            assert self.export["id"] == self.frame and self.export["status"] == "done"
            return self.call("get_canvas", {"export_revisions_for": [self.frame]}, "verified")
        assert self.phase == "verified"
        self.revision = _last_tool_json(messages, "export_revisions")["export_revisions"][self.frame]["content_revision"]
        assert self.revision == self.export["content_revision"]
        self.phase = "done"
        return _reply(COMPLETE)

    def place(self, asset, rect, phase):
        return self.call("place_image", {**rect, "id": asset, "frame": self.frame,
                                         "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1}}, phase)


async def test_imported_title_uses_shared_tools(app_url, local_agent, mock_ws, ws_forward, monkeypatch):
    folder = Path(os.environ["TITLE_REPLAY_INPUT"])
    out = Path(os.environ["MANUAL_QUOTE_OUT"])
    spec = json.loads((folder / "layout.json").read_text())
    source, patch = ((folder / name).read_bytes() for name in ("source.png", "patch.png"))
    assert sha256(source).hexdigest() == spec["source_sha256"]
    assert sha256(patch).hexdigest() == spec["patch_sha256"]
    bundle = out / f"{SLUG}.zip"
    write_zip(bundle, spec)
    _, state = local_agent
    planner = TitlePlanner()
    state["respond"] = planner.respond
    write_settings(**{"enable-mcp": True, "memory-enabled": False, "proactive-memory": False,
                      "proactive-skills": False, "proactive-review": False})
    monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))

    async with async_playwright() as playwright:
        engine = await playwright.chromium.launch()
        context = await engine.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.route("**/api/userdata?dir=*", _listing)
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(app_url)
            await page.get_by_test_id("rail-skills").click(timeout=10000)
            await page.get_by_test_id("skills-create-menu").click()
            await page.get_by_test_id("skills-import").click()
            await page.get_by_test_id("skill-import-zip-input").set_input_files(str(bundle))
            await page.get_by_test_id("skill-import-dialog").wait_for(state="detached")
            await page.keyboard.press("Escape")
            personal = page.get_by_test_id("skills-group-yours")
            await personal.locator(f'[data-testid="skills-wall-card"][data-skill="{SLUG}"]').get_by_role("heading", name=TITLE).click()
            await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(TITLE)
            await _bind_open_project(page)
            old = await upload_original(page, "source.png", source, -1800)
            patch_id = await upload_original(page, "patch.png", patch, -3100)
            composer = page.locator(".ca-composer__input")
            await composer.fill("读取附件，保留原图，在新画板局部复排标题并导出一张 1× PNG。")
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            assert (await sent.value).request.post_data_json["skill_id"] == SLUG
            await page.get_by_text(COMPLETE, exact=True).wait_for(timeout=60000)
            assert planner.phase == "done" and planner.recipe == spec
            assert planner.source == old and planner.patch == patch_id
            result = await raw_download(page, planner.export["url"])
            actual_sha = sha256(result).hexdigest()
            assert actual_sha == planner.export["sha256"] == spec["expected_sha256"]
            with Image.open(BytesIO(result)) as loaded, Image.open(BytesIO(source)) as before:
                assert loaded.size == before.size == (spec["frame"]["width"], spec["frame"]["height"])
                difference = ImageChops.difference(loaded.convert("RGBA"), before.convert("RGBA"))
                bounds = difference.getbbox(alpha_only=False)
                x0, y0, x1, y1 = spec["allowed_change"]
                assert x0 <= bounds[0] < bounds[2] <= x1 and y0 <= bounds[1] < bounds[3] <= y1, bounds
            assert not (mock_ws["quotes"] or mock_ws["submits"])
            await page.evaluate("id => {const ed = window.__caEditor; ed.select(id); ed.zoomToSelection({animation:{duration:0}}); ed.selectNone()}", planner.frame)
            await page.screenshot(path=out / "external-title-canvas.jpg", quality=89,
                                  mask=[page.get_by_test_id("ws-balance")])
            (out / "external-title.png").write_bytes(result)
            evidence = {"skill": SLUG, "layout": spec, "calls": planner.calls, "sha256": actual_sha,
                        "revision": planner.revision, "changed_pixel_bounds": bounds, "supplier_submits": 0}
            (out / "receipt.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        finally:
            await engine.close()
