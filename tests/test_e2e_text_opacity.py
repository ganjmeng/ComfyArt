"""Browser regression for opacity in artboard text verification."""

import pytest

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401


async def test_artboard_skips_transparent_revised_text(app_url, mock_ws):
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            page = await browser.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.e2e', '1')")
            await page.goto(app_url + "?project=opacity-check&new=1")
            await page.wait_for_function("window.__caEditor && window.__comfyartE2E?.command && !location.search.includes('new=')")

            async def call(action, args):
                reply = await page.evaluate(
                    "([action, args]) => window.__comfyartE2E.command(action, args)", [action, args],
                )
                assert reply["ok"], reply
                return reply["result"]

            frame = (await call("create_frame", {"width": 400, "height": 240}))["id"]

            async def add_text(text, y):
                return (await call("add_text", {"frame": frame, "text": text, "x": 20, "y": y}))["id"]

            own = await add_text("Old title", 20)
            nested = await add_text("Old caption", 80)
            control = await add_text("Visible footer", 190)
            sibling = await add_text("Caption detail", 135)
            group = "shape:caption-group"
            parents = await page.evaluate(
                """([nested, sibling, group]) => {
                    const editor = window.__caEditor
                    editor.groupShapes([nested, sibling], { groupId: group, select: false })
                    return [editor.getShape(nested)?.parentId, editor.getShape(group)?.parentId]
                }""",
                [nested, sibling, group],
            )
            assert parents == [group, frame]

            query = {
                "export_revisions_for": [frame],
                "_verify_texts": [
                    {"id": own, "text": "New title", "frame_id": frame},
                    {"id": nested, "text": "New caption", "frame_id": frame},
                    {"id": control, "text": "Visible footer", "frame_id": frame},
                ],
            }

            await call("update_shapes", {"updates": [
                {"id": own, "text": "New title", "opacity": 0},
                {"id": nested, "text": "New caption", "opacity": 1},
                {"id": group, "opacity": 0},
            ]})
            invisible = await call("get_canvas", query)
            layer = (await call("get_canvas", {"ids": [nested]}))["shapes"][0]
            assert layer["transparent_ancestor"] == group and "opacity" not in layer

            await call("update_shapes", {"updates": [
                {"id": own, "opacity": 0.5},
                {"id": group, "opacity": 0.5},
            ]})
            translucent = await call("get_canvas", query)

            assert "transparent_ancestor" not in (await call("get_canvas", {"ids": [nested]}))["shapes"][0]
            assert invisible["verified_text_ids"] == [control]
            assert translucent["verified_text_ids"] == [own, nested, control]
            revision = translucent["export_revisions"][frame]
            assert (revision["width"], revision["height"]) == (400, 240)
            assert revision["content_revision"] != invisible["export_revisions"][frame]["content_revision"]
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
