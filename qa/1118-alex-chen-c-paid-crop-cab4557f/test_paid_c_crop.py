"""Native editor proof for the widest-margin exact crop of paid direction C."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin

import numpy as np
from PIL import Image
from playwright.async_api import async_playwright

from conftest import write_settings
from crop_audit import PAID_SHA, RENDER_SIZE
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws
from test_skill_e2e_portrait_studio import ws_forward


HERE = Path(__file__).parent
AUDIT = json.loads((HERE / "crop-results.json").read_text())
CROP = AUDIT["conservative"]["max_margin_portrait_free_mobile_crop"]
OUT = Path(os.environ["ALEX_PREVIEW_OUT"])
SOURCE = Path(os.environ["ALEX_PAID_ORIGINAL"])
PIN = [
    "cab4557fec223042f625e2ec28fa5f4b2fe2d815",
    "83f6015edc36081c3ca34f221c6553316a8434b0",
    "bfb5aa1fd3ef4ba5900bf351c91148741928fe20",
]
STATE = """ids => {
    const editor = window.__caEditor;
    return ids.map(id => {
        const shape = editor.getShape(id);
        const asset = shape.props.assetId && editor.getAsset(shape.props.assetId);
        return {id, parent: shape.parentId, type: shape.type, props: shape.props,
                asset: asset ? {id: asset.id, src: asset.props.src} : null};
    });
}"""


def digest(data):
    return sha256(data).hexdigest()


async def test_exact_paid_c_crop_native(app_url, mock_ws, ws_forward):
    assert os.environ["GATE"] == "1" and os.environ["WAVESPEED_API_KEY"] == "mock-not-a-real-key"
    assert subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True
    ).splitlines() == PIN
    original_bytes = SOURCE.read_bytes()
    assert digest(original_bytes) == PAID_SHA
    with Image.open(BytesIO(original_bytes)) as source_image:
        assert source_image.size == (2048, 1536)
        source_pixels = source_image.crop(CROP).convert("RGB")
    width, height = RENDER_SIZE
    left, top, right, bottom = CROP
    assert (right - left) == 4 * (bottom - top)
    expected_crop = dict(left=left/2048, top=top/1536, right=right/2048, bottom=bottom/1536)
    write_settings(**{"enable-mcp": True})
    calls = Counter()
    blocked = []
    evidence = {"verified": False, "app_pins": PIN, "source_sha256": PAID_SHA,
                "paid_direction_selection": None, "crop_xyxy": CROP, "new_spend_usd": "0"}
    async with async_playwright() as runtime:
        browser = await runtime.chromium.launch()
        context = await browser.new_context(viewport={"width": 1500, "height": 950}, locale="en-US",
                                            service_workers="block", accept_downloads=True)

        async def block_supplier(route):
            if route.request.method == "POST" and "/wavespeed/run" in route.request.url:
                blocked.append("generation attempt")
                await route.abort()
            else:
                await route.continue_()

        await context.route("**/*", block_supplier)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(app_url + "?project=alex-c-crop-qa&new=1")
            await page.wait_for_function("() => !!window.__caEditor")
            await page.wait_for_function("() => !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            project, _ = await _bind_open_project(page)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(
                {"name": "archived-paid-board.png", "mimeType": "image/png", "buffer": original_bytes})
            await page.get_by_test_id("user-ref-chip").wait_for(timeout=15000)
            [source] = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                .filter(s => s.type === 'image').map(s => s.id)""")
            [unmodified] = await page.evaluate(STATE, [source])
            source_url = urljoin(app_url, unmodified["asset"]["src"])
            response = await page.request.get(source_url)
            assert response.ok and await response.body() == original_bytes
            endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={project}")

            async def call(name, arguments):
                assert name in {"create_frame", "place_image", "focus", "export_artboard"}
                calls[name] += 1
                response = await page.request.post(
                    endpoint, data={"jsonrpc": "2.0", "id": sum(calls.values()), "method": "tools/call",
                                    "params": {"name": name, "arguments": arguments}}, timeout=35000)
                assert response.ok
                result = (await response.json())["result"]
                assert not result.get("isError"), (name, result)
                [text] = [item["text"] for item in result["content"] if item["type"] == "text"]
                return json.loads(text)

            frame = (await call("create_frame", {"name": "Direction C · exact 4:1 crop audit",
                                                 "x": 1040, "y": 270, "width": width, "height": height}))["id"]
            tile = (await call("place_image", {"id": source, "frame": frame, "x": 0, "y": 0,
                                              "width": width, "height": height, "crop": expected_crop}))["id"]
            state = await page.evaluate(STATE, [source, frame, tile])
            assert state[0] == unmodified and state[-1]["asset"] == state[0]["asset"]
            assert state[-1]["parent"] == frame
            assert state[-1]["props"]["crop"] == {
                "topLeft": {"x": expected_crop["left"], "y": expected_crop["top"]},
                "bottomRight": {"x": expected_crop["right"], "y": expected_crop["bottom"]},
            }
            export = await call("export_artboard", {"id": frame, "width": width, "height": height})
            response = await page.request.get(urljoin(app_url, export["url"]))
            assert response.ok
            payload = await response.body()
            assert digest(payload) == export["sha256"]
            with Image.open(BytesIO(payload)) as target:
                assert target.format == "PNG" and target.size == RENDER_SIZE
                actual = np.asarray(target.convert("RGB"), dtype=np.int16)
            expected = np.asarray(source_pixels.resize(RENDER_SIZE, Image.Resampling.BILINEAR), dtype=np.int16)
            rgb_delta = float(np.abs(actual - expected).mean())
            evidence["rgb_channel_mae_vs_independent_source_crop"] = round(rgb_delta, 4)
            assert rgb_delta < 3.0
            (OUT / "native-crop-1584x396.png").write_bytes(payload)
            backend = urljoin(app_url, f"/api/comfyart/projects/{project}")
            for _ in range(100):
                response = await page.request.get(backend)
                assert response.ok
                persisted = (await response.json())["document"]["store"]
                if all(identity in persisted for identity in (source, frame, tile)):
                    break
                await page.wait_for_timeout(100)
            else:
                evidence["unsaved_document_types"] = [record["typeName"] for record in persisted.values()]
                raise AssertionError("The crop frame was not stored")
            evidence["persisted_record_types"] = [persisted[identity]["type"] for identity in (source, frame, tile)]
            evidence["persisted_document_record_count"] = len(persisted)
            await page.close()
            page = await context.new_page()
            browser_errors = []
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.on("console", lambda msg: browser_errors.append(msg.text) if msg.type == "error" else None)
            await page.goto(f"{app_url}?project={project}", wait_until="domcontentloaded")
            try:
                await page.wait_for_function("ids=>ids.every(id=>window.__caEditor?.getShape(id))",
                                             arg=[source, frame, tile], timeout=16000)
            except Exception:
                evidence.update(browser_errors=browser_errors, page_url=page.url,
                                reopen_shapes=await page.evaluate("""() => window.__caEditor?.store.allRecords()
                                    .filter(record => record.typeName === 'shape').map(record => [record.id,record.type])"""))
                raise
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            await _bind_open_project(page)
            assert await page.evaluate(STATE, [source, frame, tile]) == state
            response = await page.request.get(source_url)
            assert response.ok and await response.body() == original_bytes
            await call("focus", {"ids": [frame]})
            await page.wait_for_function("""id=>{
                const im=document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`);
                return im?.complete&&im.naturalWidth>0;
            }""", arg=tile, timeout=14000)
            await page.screenshot(path=OUT / "reopened-native-crop.jpg", type="jpeg", quality=90)
            await page.locator(".ca-top").get_by_role("button", name="Export", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="Export options")
            await dialog.get_by_role("button", name="1x", exact=True).click()
            async with page.expect_download() as download:
                await dialog.get_by_role("button", name="Export", exact=True).click()
            assert (await (await download.value).path()).read_bytes() == payload
            assert not mock_ws["quotes"] and not mock_ws["submits"] and not blocked
            evidence.update(verified=True, export_sha256=digest(payload), dimensions=list(RENDER_SIZE),
                            reread_source_exact=True, reopen_export_exact=True, normalized_crop=expected_crop,
                            supplier_quotes=0, supplier_submissions=0,
                            number_of_picture_layers=1, added_copy_layers=0)
        finally:
            evidence.update(mcp_tools=calls, supplier_attempts=blocked)
            (OUT / "native-receipt.json").write_text(json.dumps(evidence, indent=2)+"\n")
            if not evidence["verified"]:
                await page.screenshot(path=OUT / "diagnostic.jpg", type="jpeg", timeout=5000)
            await browser.close()
