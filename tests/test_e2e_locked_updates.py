"""Browser regression for atomic update_shapes batches against locked canvas layers."""
from __future__ import annotations

import pytest

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401


@pytest.mark.parametrize("lock_parent", [False, True], ids=["text-lock", "artboard-lock"])
async def test_update_shapes_rejects_locked_batch_atomically(app_url, mock_ws, lock_parent):
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as error:
            pytest.skip(f"Chromium unavailable: {error}")
        try:
            page = await browser.new_page(locale="en-US")
            await page.add_init_script(
                "localStorage.setItem('comfyart.lang', 'en');"
                "localStorage.setItem('comfyart.e2e', '1');"
            )
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.wait_for_function("() => typeof window.__comfyartE2E?.command === 'function'")

            async def command(action, **args):
                return await page.evaluate(
                    "([action, args]) => window.__comfyartE2E.command(action, args)",
                    [action, args],
                )

            async def result(action, **args):
                response = await command(action, **args)
                assert response["ok"] is True, response
                return response["result"]

            async def read_layers():
                canvas = await result("get_canvas", ids=[free_id, protected_id])
                return {shape["id"]: shape for shape in canvas["shapes"]}

            async def set_lock(locked):
                await page.evaluate(
                    """([id, isLocked]) => {
                        const editor = window.__caEditor
                        const { type } = editor.getShape(id)
                        editor.run(() => editor.updateShape({ id, type, isLocked }), {
                            ignoreShapeLock: true,
                        })
                    }""",
                    [lock_id, locked],
                )

            free_id = (await result("add_text", text="Juniper Transit", x=20, y=20))["id"]
            frame_args = {}
            if lock_parent:
                frame_id = (await result(
                    "create_frame", name="Copper Finch timetable", x=420, y=20,
                    width=320, height=180,
                ))["id"]
                frame_args = {"frame": frame_id}
            protected_id = (await result(
                "add_text", text="Copper Finch", x=30, y=65, **frame_args,
            ))["id"]
            lock_id = frame_args.get("frame", protected_id)
            updates = [
                {"id": free_id, "text": "Juniper Express"},
                {"id": protected_id, "text": "Copper Finch Limited"},
            ]

            await set_lock(True)
            rejected = await command("update_shapes", updates=updates)
            assert rejected["ok"] is False, rejected
            assert "lock" in rejected["error"].lower(), rejected
            layers = await read_layers()
            assert layers[free_id]["name"] == "Juniper Transit"
            assert layers[protected_id]["name"] == "Copper Finch"
            assert layers[protected_id].get("locked") is True, layers[protected_id]

            if lock_parent:
                move = await command("update_shapes", updates=[{**updates[0], "frame": lock_id}])
                assert move["ok"] is False and "lock" in move["error"].lower(), move
                assert (await read_layers())[free_id] == layers[free_id]

            await set_lock(False)
            assert (await result("update_shapes", updates=updates))["updated"] == [free_id, protected_id]
            layers = await read_layers()
            assert layers[free_id]["name"] == "Juniper Express"
            assert layers[protected_id]["name"] == "Copper Finch Limited"
            assert layers[protected_id].get("locked", False) is False
            assert mock_ws["submits"] == []
        finally:
            await browser.close()
