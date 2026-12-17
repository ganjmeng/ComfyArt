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

            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files({
                "name": "palette.png", "mimeType": "image/png",
                "buffer": _png(lambda draw: draw.rectangle((96, 96, 223, 255), fill=(80, 130, 200))),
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
            await change_source(local_src)
            await pw.expect(cards).to_have_count(0)

            path, query = local_src.split("?", 1)
            alias = path + "?" + "&".join(reversed(query.split("&")))
            for src, saved in [(local_src, True), (alias, False)]:
                await change_source(src)
                note = purpose if saved else "Replace this purpose"
                result = await call("save_project_reference", id=image_id, purpose=note)
                assert not result["isError"], result
                assert json.loads(result["content"][0]["text"]) == {"id": image_id, "saved": saved}
                await pw.expect(cards).to_have_count(1)
                await pw.expect(cards.get_by_test_id("project-reference-note")).to_have_text(purpose)
            await change_source(local_src)
            images = await page.evaluate(
                "() => window.__caEditor.getCurrentPageShapes().filter(shape => shape.type === 'image')"
            )
            assert images == [image]

            project_url = urljoin(page.url, f"/api/comfyart/projects/{project}")
            for _ in range(50):
                response = await page.request.get(project_url)
                if response.ok and purpose in await response.text():
                    break
                await sleep(0.1)
            else:
                pytest.fail("Project autosave did not persist the reference purpose")
            await page.goto(app_url + f"?project={project}")
            await page.locator(".ca-composer__mode").wait_for()
            if not await page.get_by_test_id("project-references").is_visible():
                await toggle.click()
            await pw.expect(cards).to_have_count(1)
            await pw.expect(cards.get_by_test_id("project-reference-note")).to_have_text(purpose)
            await page.goto(app_url + "?project=another-reference-project&new=1")
            await page.locator(".ca-composer__mode").wait_for()
            await page.locator(".lm-loader").wait_for(state="hidden")
            if not await page.get_by_test_id("project-references").is_visible():
                await toggle.click()
            await page.get_by_test_id("project-references").wait_for()
            await pw.expect(cards).to_have_count(0)
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
