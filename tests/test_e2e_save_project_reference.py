"""Save a placed image and its purpose to the current project's reference panel."""

import json
import re
from asyncio import sleep
from pathlib import Path
from shutil import which
from urllib.parse import urljoin

import pytest

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import _png, app_url, mock_ws, pw  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "dist/index.html").is_file(), reason="needs built dist/")


async def test_save_project_reference_mcp(app_url, mock_ws, ws_forward):
    write_settings(**{"enable-mcp": True})
    purpose = "Use the palette for the cover."
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(executable_path=which("chromium"))
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            context = await browser.new_context()
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.goto(app_url + "?project=save-reference-1610&new=1")
            await page.locator(".ca-composer__mode").wait_for()
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            project, _ = await _bind_open_project(page)
            endpoint = urljoin(page.url, f"/api/comfyart/mcp?project={project}")

            async def call(tool, **arguments):
                response = await page.request.post(endpoint, data={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": tool, "arguments": arguments},
                })
                assert response.ok
                return (await response.json())["result"]

            png = _png(lambda draw: draw.rectangle((96, 96, 223, 255), fill=(80, 130, 200)))
            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files({
                "name": "palette.png", "mimeType": "image/png",
                "buffer": png,
            })
            image = await (await page.wait_for_function("""() => window.__caEditor.getCurrentPageShapes().find(
                shape => shape.type === 'image' &&
                    window.__caEditor.getAsset(shape.props.assetId)?.props.src.includes('/view?'))""")).json_value()
            image_id = image["id"]
            frame = await call("create_frame", name="Reference proof", width=320, height=180)
            assert not frame["isError"]
            frame_id = json.loads(frame["content"][0]["text"])["id"]

            toggle = page.get_by_test_id("project-reference-toggle")
            cards = page.get_by_test_id("project-reference-card")
            await toggle.click()
            for shape_id, note in [
                ("shape:missing", purpose), ("https://example.invalid/palette.png", purpose),
                (frame_id, purpose), (image_id, "   "), (image_id, "A" * 501),
            ]:
                rejected = await call("save_project_reference", id=shape_id, purpose=note)
                assert rejected["isError"] and "example.invalid" not in str(rejected), rejected
            external = "https://example.invalid/palette.png"
            await page.route(external, lambda route: route.abort())
            asset_id = image["props"]["assetId"]

            async def change_source(src):
                return await page.evaluate("""([id, src]) => {
                    const editor = window.__caEditor, asset = editor.getAsset(id);
                    editor.updateAssets([{ ...asset, props: { ...asset.props, src } }]);
                    return asset.props.src;
                }""", [asset_id, src])

            local_src = await change_source(external)
            rejected = await call("save_project_reference", id=image_id, purpose=purpose)
            assert rejected["isError"], rejected
            await change_source(local_src + "&preview=webp")
            assert (await call("save_project_reference", id=image_id, purpose=purpose))["isError"]
            await change_source(local_src)
            await pw.expect(cards).to_have_count(0)

            path, query = local_src.split("?", 1)
            alias = path + "?" + "&".join(reversed(query.split("&")))
            reference_id = None
            for src, saved in [(local_src, True), (alias, False)]:
                await change_source(src)
                note = purpose if saved else "Replace this purpose"
                result = await call("save_project_reference", id=image_id, purpose=note)
                assert not result["isError"], result
                receipt = json.loads(result["content"][0]["text"])
                if saved:
                    reference_id = receipt["reference_id"]
                    assert re.fullmatch(r"reference:[0-9a-f]{64}", reference_id)
                assert receipt == {
                    "id": image_id, "saved": saved, "reference_id": reference_id,
                    "source_width": 512, "source_height": 512,
                }
                await pw.expect(cards).to_have_count(1)
                await pw.expect(cards.get_by_test_id("project-reference-note")).to_have_text(purpose)
            await change_source(local_src)
            images = await page.evaluate(
                "() => window.__caEditor.getCurrentPageShapes().filter(shape => shape.type === 'image')"
            )
            assert images == [image]

            await page.evaluate("(id) => window.__caEditor.deleteShapes([id])", image_id)
            project_url = urljoin(page.url, f"/api/comfyart/projects/{project}")
            for _ in range(50):
                response = await page.request.get(project_url)
                if response.ok:
                    snapshot = await response.text()
                    if purpose in snapshot and image_id not in snapshot:
                        break
                await sleep(0.1)
            else:
                pytest.fail("Project autosave did not persist the reference and canvas deletion")
            ws_forward.clear()
            await page.goto(app_url + f"?project={project}")
            await page.locator(".ca-composer__mode").wait_for()
            if not await page.get_by_test_id("project-references").is_visible():
                await toggle.click()
            await pw.expect(cards).to_have_count(1)
            await pw.expect(cards.get_by_test_id("project-reference-note")).to_have_text(purpose)
            await _bind_open_project(page)
            assert await page.evaluate("(id) => !window.__caEditor.getShape(id)", image_id)
            placement = {
                "id": reference_id, "frame": frame_id, "x": 0, "y": 0, "width": 180, "height": 180,
                "crop": {"left": 0, "top": 0, "right": 1, "bottom": 1},
            }
            placed = await call("place_image", **placement)
            assert not placed["isError"], placed
            receipt = json.loads(placed["content"][0]["text"])
            assert set(receipt) == {"id", "crop_width_px", "crop_height_px", "scale_x", "scale_y"}
            assert (receipt["crop_width_px"], receipt["crop_height_px"]) == (512, 512)
            placed_id = receipt["id"]
            placed_src = await page.evaluate("""([id, frame]) => {
                const editor = window.__caEditor, shape = editor.getShape(id);
                if (shape?.type === 'image' && shape.parentId === frame)
                    return editor.getAsset(shape.props.assetId)?.props.src;
            }""", [placed_id, frame_id])
            assert placed_src
            pixels = await page.request.get(urljoin(page.url, placed_src))
            assert pixels.ok and await pixels.body() == png
            await pw.expect(cards.get_by_test_id("project-reference-note")).to_have_text(purpose)

            shelf = await page.evaluate("() => window.__caEditor.getDocumentSettings().meta.references")
            await cards.get_by_test_id("project-reference-menu").click()
            await page.get_by_role("button", name=re.compile(r"^(Remove|移除)$")).click()
            await pw.expect(cards).to_have_count(0)
            shape_ids = "() => window.__caEditor.getCurrentPageShapes().map(shape => shape.id).sort()"
            expected_shapes = sorted([frame_id, placed_id])
            assert await page.evaluate(shape_ids) == expected_shapes
            rejected = await call("place_image", **placement)
            assert rejected["isError"], rejected
            assert await page.evaluate(shape_ids) == expected_shapes

            ws_forward.clear()
            await page.goto(app_url + "?project=another-reference-project&new=1")
            await page.locator(".ca-composer__mode").wait_for()
            await page.locator(".lm-loader").wait_for(state="hidden")
            if not await page.get_by_test_id("project-references").is_visible():
                await toggle.click()
            await page.get_by_test_id("project-references").wait_for()
            await pw.expect(cards).to_have_count(0)
            # Even a cloned shelf with the same source URL and card key has its own scope.
            other, _ = await _bind_open_project(page)
            assert other != project
            endpoint = urljoin(page.url, f"/api/comfyart/mcp?project={other}")
            await page.evaluate("""refs => {
                const e = window.__caEditor;
                e.updateDocumentSettings({meta: {...e.getDocumentSettings().meta, references: refs}})
            }""", shelf)
            await pw.expect(cards).to_have_count(1)
            frame = await call("create_frame", width=180, height=180)
            placement["frame"] = json.loads(frame["content"][0]["text"])["id"]
            rejected = await call("place_image", **placement)
            assert rejected["isError"] and "Reference unavailable" in str(rejected)
            assert await page.evaluate(shape_ids) == [placement["frame"]]
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
