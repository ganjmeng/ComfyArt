"""Zero-fee native editable board from separately verified paid image regions."""
from __future__ import annotations

from base64 import b64decode
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from playwright.async_api import async_playwright

from ComfyArt.api import mcp_commands
from board_sources import compare_boards, freeze_layers, png, sha
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


FIXTURE = Path(os.environ["MORNING_ISLE_FIXTURE"])
PROJECT = "morning-isle-abc-board"
GEOMETRY = ("x", "y", "width", "height")


def records_from_project(value, image_ids):
    result = {}
    if isinstance(value, dict):
        if value.get("id") in image_ids and value.get("type") == "image":
            result[value["id"]] = value
        for item in value.values():
            result.update(records_from_project(item, image_ids))
    elif isinstance(value, list):
        for item in value:
            result.update(records_from_project(item, image_ids))
    return result


async def test_frozen_morning_isle_board(app_url, mock_ws, ws_forward, tmp_path):
    pin = json.loads((FIXTURE / "pins.json").read_text())
    actual = subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True
    ).splitlines()
    assert actual == [pin[key] for key in ("head", "tree", "dist")]
    archive = Path(os.environ["BOARD_ARCHIVE_ROOT"])
    out = Path(os.environ["MORNING_ISLE_OUT"])
    layers, pixel_sha, excluded_c = freeze_layers(archive, tmp_path, pin)
    width, height = pin["frame_pixels"]
    write_settings(**{"enable-mcp": True})
    uploads = []
    commands = []

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1440, "height": 1100}, locale="en-US", service_workers="block"
        )
        same_origin = urlsplit(app_url).netloc
        await context.route(
            "**/*",
            lambda route: route.continue_()
            if urlsplit(route.request.url).netloc == same_origin else route.abort(),
        )
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script(
            "localStorage.setItem('comfyart.lang','en');"
            "localStorage.setItem('comfyart.e2e','1');"
            "localStorage.setItem('comfyart.theme','light');"
        )
        page.on(
            "request",
            lambda request: uploads.append(urlsplit(request.url).path)
            if request.method == "POST" and urlsplit(request.url).path == "/api/upload/image" else None,
        )
        try:
            await page.goto(f"{app_url}?project={PROJECT}&new=1")
            await page.wait_for_function("() => !!window.__caEditor")
            project, _ = await _bind_open_project(page)

            async def call(name, args):
                commands.append(name)
                return await mcp_commands.submit_command(name, args, project)

            async def images():
                return {item["id"]: item for item in (await call("get_canvas", {}))["shapes"] if item["type"] == "image"}

            async def verify_image(item, layer):
                url = urljoin(app_url, item["url"])
                assert urlsplit(url).netloc == same_origin
                response = await page.request.get(url, max_redirects=0)
                assert response.ok
                raw = await response.body()
                assert sha(raw) == layer["asset_bytes_sha256"]
                png(raw, (layer["width"], layer["height"]))

            async def export(frame_id):
                encoded = await page.evaluate("""async id => {
                    const result = await window.__caEditor.toImage([id], {
                        format: 'png', scale: 1, pixelRatio: 1, background: false, padding: 0
                    });
                    return new Promise((resolve, reject) => {
                        const reader = new FileReader();
                        reader.onload = () => resolve(reader.result.split(',')[1]);
                        reader.onerror = reject;
                        reader.readAsDataURL(result.blob);
                    });
                }""", frame_id)
                raw = b64decode(encoded)
                return raw, sha(png(raw, (width, height)).tobytes())

            async def wait_saved(expected_a_x):
                identifiers = {layer["id"] for layer in layers}
                for _ in range(80):
                    response = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
                    assert response.ok
                    snapshot = await response.json()
                    images_by_id = records_from_project(snapshot, identifiers)
                    if identifiers <= images_by_id.keys() and images_by_id[layers[1]["id"]]["x"] == expected_a_x:
                        return snapshot
                    await page.wait_for_timeout(100)
                raise AssertionError("The expected editable image positions were not persisted")

            seen = set()
            for index, layer in enumerate(layers, start=1):
                await page.locator('input[type=file][accept*=image]').first.set_input_files(layer["file"])
                await page.wait_for_function(
                    "n => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').length === n",
                    arg=index,
                )
                current = await images()
                [layer["id"]] = set(current) - seen
                seen.add(layer["id"])
                await verify_image(current[layer["id"]], layer)

            frame = (await call("create_frame", {
                "name": "Morning Isle | A · B · C",
                "x": 0, "y": 0, "width": width, "height": height,
            }))["id"]
            updates = [{"id": layer["id"], "frame": frame, **{key: layer[key] for key in GEOMETRY}} for layer in layers]
            moved = await call("update_shapes", {"updates": updates})
            assert moved["updated"] == [layer["id"] for layer in layers]

            async def check_order():
                actual = await page.evaluate("""frame => {
                    const editor = window.__caEditor;
                    return editor.getSortedChildIdsForParent(frame).map(id => {
                        const s = editor.getShape(id);
                        return {id, type: s.type, x: s.x, y: s.y, width: s.props.w, height: s.props.h};
                    });
                }""", frame)
                assert actual == [
                    {"id": layer["id"], "type": "image", **{key: layer[key] for key in GEOMETRY}}
                    for layer in layers
                ]

            await check_order()
            initial, before_pixels = await export(frame)
            assert before_pixels == pixel_sha
            editable = layers[1]
            test_x = editable["x"] + 8
            assert (await call("update_shapes", {
                "updates": [{"id": editable["id"], "x": test_x}],
            }))["updated"] == [editable["id"]]
            await wait_saved(test_x)
            _, moved_sha = await export(frame)
            assert moved_sha != pixel_sha
            assert (await call("update_shapes", {
                "updates": [{"id": editable["id"], "x": editable["x"]}],
            }))["updated"] == [editable["id"]]
            await wait_saved(editable["x"])

            ws_forward.clear()
            mcp_commands._pages.clear()
            await page.goto(f"{app_url}?project={project}")
            await page.wait_for_function("() => !!window.__caEditor")
            await _bind_open_project(page)
            await check_order()
            reopened = await images()
            assert set(reopened) == seen
            for layer in layers:
                await verify_image(reopened[layer["id"]], layer)
            final, final_pixels = await export(frame)
            assert final_pixels == pixel_sha and final == initial
            assert len(uploads) == 4 and mock_ws["quotes"] == mock_ws["submits"] == []
            await page.evaluate("""id => {
                const editor = window.__caEditor;
                editor.selectNone();
                editor.zoomToBounds(editor.getShapePageBounds(id), {inset: 42, animation: {duration: 0}});
            }""", frame)
            await page.screenshot(
                path=out / "native-reopened-board.jpg", quality=92, animations="disabled",
                mask=[page.get_by_test_id("ws-balance")],
            )
            (out / "morning-isle-native-1x.png").write_bytes(final)
            compare_boards(archive, final, out / "lovart-vs-reopened-abc.jpg")
            (out / "reopened-editable-canvas.json").write_text(
                json.dumps(await wait_saved(editable["x"]), ensure_ascii=False, indent=2) + "\n"
            )
            result = {
                "candidate": dict(zip(("head", "tree", "dist"), actual, strict=True)),
                "frozen_answers": pin["answer_ids"], "existing_paid_head": pin["paid_head"],
                "role_order": [layer["role"] for layer in layers[1:]],
                "layers": [{key: val for key, val in layer.items() if key != "file"} for layer in layers],
                "frame_id": frame, "frame_pixels": [width, height],
                "one_x_original_pixels_sha256": pixel_sha,
                "one_x_initial_export_sha256": sha(initial),
                "one_x_reopened_export_sha256": sha(final),
                "one_x_reopen_bytes_equal": True,
                "independent_a_move_and_restore_verified": True,
                "historical_c_failed_result_sha256_excluded": excluded_c,
                "changed_pixels_outside_union": 0, "local_file_imports": len(uploads),
                "native_canvas_commands": sorted(set(commands)), "external_supplier_calls": 0,
                "supplier_quotes": 0, "supplier_submissions": 0, "new_spend_usd": "0",
            }
            (out / "native-editable-board-receipt.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n"
            )
        finally:
            await browser.close()
