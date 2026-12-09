"""Native MCP text updates must target editable copy and validate the full batch."""
import asyncio
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import urljoin

from PIL import Image
from playwright.async_api import async_playwright

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


def source_image():
    if path := os.environ.get("COMFYART_TEXT_TARGET_IMAGE"):
        return Path(path).read_bytes()
    stream = BytesIO()
    Image.new("RGB", (640, 360), "#34465a").save(stream, format="PNG")
    return stream.getvalue()


async def test_skill_native_text_update_preflights_the_whole_batch(app_url, mock_ws, ws_forward):
    write_settings(**{"enable-mcp": True})
    original = source_image()
    digest = sha256(original).hexdigest()
    output = os.environ.get("COMFYART_TEXT_TARGET_OUT")
    out = Path(output) if output else None
    lang = os.environ.get("COMFYART_TEXT_TARGET_LANG", "en")

    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path=os.environ.get("COMFYART_TEXT_TARGET_CHROMIUM") or None)
        context = await browser.new_context(viewport={"width": 1440, "height": 920},
                                            locale={"en": "en-US", "zh": "zh-CN"}[lang],
                                            reduced_motion="reduce", service_workers="block")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script(f"""
            localStorage.setItem('comfyart.lang', {json.dumps(lang)});
            localStorage.setItem('comfyart.theme', 'light');
            localStorage.setItem('comfyart.e2e', '1');
        """)
        await page.goto(app_url + "?project=qa-mcot-text-target&new=1")
        await page.wait_for_function("() => Boolean(window.__caEditor)")
        project, _ = await _bind_open_project(page)
        endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={project}")
        counts = {}

        async def call(name, arguments):
            counts[name] = counts.get(name, 0) + 1
            reply = await page.request.post(endpoint, data={
                "jsonrpc": "2.0", "id": sum(counts.values()), "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            })
            assert reply.ok
            return (await reply.json())["result"]

        async def tool(name, arguments):
            result = await call(name, arguments)
            assert not result.get("isError"), result
            return json.loads(result["content"][0]["text"])

        async def scene():
            return {item["id"]: item for item in (await tool("get_canvas", {}))["shapes"]}

        async def capture(filename):
            if out:
                await page.evaluate("() => document.fonts.ready")
                await page.locator("img.tl-image").first.evaluate("image => image.decode()")
                await page.screenshot(path=out / filename, type="jpeg", quality=89)

        async def verify_paid_source(row):
            response = await page.request.get(urljoin(app_url, row["url"]), max_redirects=0)
            assert response.ok
            assert sha256(await response.body()).hexdigest() == digest

        picker = page.locator('.ca-dock input[type=file][accept*=image]')
        await picker.set_input_files({"name": "sona-hero.png", "mimeType": "image/png", "buffer": original})
        uploaded = await page.wait_for_function(r"""() => {
          const editor = window.__caEditor
          return editor.getCurrentPageShapes().find(shape => shape.type === 'image' &&
            /\/view[?]/.test(editor.getAsset(shape.props.assetId)?.props.src || ''))?.id
        }""")
        raster_id = await uploaded.json_value()
        raster = (await scene())[raster_id]
        await verify_paid_source(raster)
        frame = (await tool("create_frame", {"name": "SONA · Hero", "x": 150, "y": 150,
                                             "width": 816, "height": 520}))["id"]
        await tool("update_shapes", {"updates": [{"id": raster_id, "frame": frame,
                   "x": 158, "y": 158, "width": 800, "height": 450}]})
        old_copy = "Compact form. Room-filling sound."
        text_id = (await tool("add_text", {"frame": frame, "text": old_copy, "x": 24, "y": 470,
                                           "font_size": 24, "color": "#172333", "width": 740}))["id"]

        async def shape_records():
            return await page.evaluate(
                "ids => ids.map(id => window.__caEditor.getShape(id))", [frame, raster_id, text_id]
            )

        await tool("focus", {"ids": [frame]})
        await page.wait_for_function("() => window.__caEditor.getZoomLevel() >= .8")
        await capture("original-editable-copy.jpg")
        original_scene = await scene()
        original_records = await shape_records()
        assert original_scene[text_id]["type"] == "ca-text"
        assert original_scene[text_id]["name"] == old_copy

        wrong = await call("update_shapes", {"updates": [{"id": raster_id, "text": "Wrong image target"}]})
        assert await scene() == original_scene
        mixed = await call("update_shapes", {"updates": [
            {"id": text_id, "text": "Partial edit", "x": original_scene[text_id]["x"] + 12},
            {"id": raster_id, "text": "Wrong image target", "x": original_scene[raster_id]["x"] + 12},
        ]})
        after_mixed = await scene()
        await capture("after-invalid-batch.jpg")
        if out:
            (out / "invalid.json").write_text(json.dumps({
                "wrong_image_target_reported_error": wrong.get("isError", False),
                "mixed_batch_reported_error": mixed.get("isError", False),
                "copy_changed_after_invalid_batch": after_mixed[text_id] != original_scene[text_id],
                "image_signature_changed_after_invalid_batch": after_mixed[raster_id] != original_scene[raster_id],
                "source_sha256": digest,
            }, indent=2) + "\n")
        assert wrong.get("isError"), wrong
        assert mixed.get("isError"), mixed
        assert {"en": "editable text", "zh": "没有可编辑文字"}[lang] in wrong["content"][0]["text"]
        assert "get_canvas" in mixed["content"][0]["text"]
        assert after_mixed == original_scene
        assert await shape_records() == original_records

        invalid_font_batch = await call("update_shapes", {"updates": [
            {"id": text_id, "text": "Partial edit", "frame": ""},
            {"id": raster_id, "font_weight": 600},
        ]})
        assert invalid_font_batch.get("isError"), invalid_font_batch
        assert "font_size and font_weight require an editable text shape" in invalid_font_batch["content"][0]["text"]
        assert await shape_records() == original_records

        revised_copy = "Compact form. Clear, room-filling sound."
        result = await tool("update_shapes", {"updates": [
            {"id": text_id, "text": revised_copy, "font_size": 26, "font_weight": 650, "color": "#1D564A"},
        ]})
        assert result == {"updated": [text_id]}
        revised = await scene()
        assert revised[text_id]["name"] == revised_copy
        assert (revised[text_id]["font_size"], revised[text_id]["font_weight"]) == (26, 650)
        assert revised[text_id]["text_color"] == "#1D564A"
        assert revised[text_id]["frame"] == frame
        assert {key: row for key, row in revised.items() if key != text_id} == {
            key: row for key, row in original_scene.items() if key != text_id
        }
        await verify_paid_source(revised[raster_id])

        await _wait_for_persisted_copy(page, app_url, project, text_id, revised_copy)
        ws_forward.clear()
        mcp_commands._pages.clear()
        await page.goto(app_url + f"?project={project}")
        await page.wait_for_function("id => Boolean(window.__caEditor?.getShape(id))", arg=text_id, timeout=12000)
        await _bind_open_project(page)
        reopened = await scene()
        assert set(reopened) == set(revised)
        assert {key: row for key, row in reopened.items() if key != text_id} == {
            key: row for key, row in revised.items() if key != text_id
        }
        assert {key: val for key, val in reopened[text_id].items() if key != "height"} == {
            key: val for key, val in revised[text_id].items() if key != "height"
        }
        assert reopened[text_id]["height"] > 0
        await verify_paid_source(reopened[raster_id])
        await tool("focus", {"ids": [frame]})
        await page.wait_for_function("() => window.__caEditor.getZoomLevel() >= .8")
        await capture("editable-copy-reopened.jpg")
        assert not mock_ws["quotes"] and not mock_ws["submits"]
        if out:
            (out / "receipt.json").write_text(json.dumps({
                "source_sha256": digest, "source_verified_after_reopen": True,
                "original_copy": old_copy, "reopened_copy": revised_copy,
                "same_editable_id": True, "other_scene_items_unchanged": True,
                "invalid_font_batch_left_all_records_unchanged": True,
                "invalid_batch_screenshot_byte_match": (out / "original-editable-copy.jpg").read_bytes()
                    == (out / "after-invalid-batch.jpg").read_bytes(),
                "diagnostic_language": lang,
                "tool_calls": counts, "supplier_tasks": 0, "new_cost_usd": 0,
            }, indent=2) + "\n")
        await browser.close()


async def _wait_for_persisted_copy(page, app_url, project, text_id, revised_copy):
    endpoint = urljoin(app_url, f"/api/comfyart/projects/{project}")
    async with asyncio.timeout(12):
        while True:
            response = await page.request.get(endpoint)
            if response.ok:
                snapshot = await response.json()
                text = snapshot.get("document", {}).get("store", {}).get(text_id, {}).get("props", {}).get("text")
                if text == revised_copy:
                    return
            await asyncio.sleep(0.1)
