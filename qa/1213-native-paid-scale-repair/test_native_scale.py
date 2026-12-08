"""Replay a reversible scale correction on a paid original, offline."""
import asyncio
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode, urljoin

from PIL import Image
from playwright.async_api import async_playwright

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws
from test_skill_e2e_portrait_studio import ws_forward


OUTPUT = Path(os.environ["NATIVE_SCALE_OUT"])
PINS = ["cab4557fec223042f625e2ec28fa5f4b2fe2d815",
        "83f6015edc36081c3ca34f221c6553316a8434b0",
        "bfb5aa1fd3ef4ba5900bf351c91148741928fe20"]
ORIGINAL_SHA = "7afb9e7d6ebb198c53b552a3db1a0fd77570bb035bd323e0c8b8aee1def0cbf1"
PAGE = 1024
CUP = (393, 390, 908, 801)
WORKER = (151, 570, 366, 793)
PAPER = (155, 287, 370, 510)
PRINT = (340, 152, 684, 266)
TARGET = (251, 646, 387, 787)


def digest(data):
    return sha256(data).hexdigest()


def crop(rect):
    x, y, right, bottom = rect
    return {"left": x / PAGE, "top": y / PAGE, "right": right / PAGE, "bottom": bottom / PAGE}


def ink_height(image, rect):
    ink = image.crop(rect).point(lambda value: 255 if value < 75 else 0)
    band = ink.getbbox()
    assert band is not None
    return band[3] - band[1]


async def test_paid_original_scaled_with_native_image_layers(app_url, mock_ws, ws_forward):
    assert os.environ["GATE"] == "1"
    assert os.environ["WAVESPEED_API_KEY"] == "mock-not-a-real-key"
    assert subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == PINS
    data = Path(os.environ["NATIVE_SCALE_SOURCE"]).read_bytes()
    assert digest(data) == ORIGINAL_SHA
    source_image = Image.open(BytesIO(data)).convert("L")
    assert source_image.size == (PAGE, PAGE)
    assert ink_height(source_image, CUP) == 388
    assert ink_height(source_image, WORKER) == 193
    write_settings(**{"enable-mcp": True})
    calls = Counter()
    async with async_playwright() as launcher:
        browser = await launcher.chromium.launch()
        context = await browser.new_context(viewport={"width": 1560, "height": 1080}, locale="en-US",
                                            service_workers="block", accept_downloads=True)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        write_log = []
        def capture_write(request):
            if request.method == "PUT" and "/projects/" in request.url:
                raw = request.post_data_json
                store = raw.get("snapshot", {}).get("document", {}).get("store", {})
                write_log.append({"project": request.url.split("/")[-1],
                                  "shapes": [key for key in store if key.startswith("shape:")]})
        page.on("request", capture_write)
        await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')")
        await page.goto(app_url + "?project=naive-archived-native-scale&new=1")
        await page.wait_for_function("() => !!window.__caEditor && !new URL(location.href).searchParams.has('new')")
        await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
        project, _ = await _bind_open_project(page)
        await page.locator('.ca-composer__foot input[type="file"]').set_input_files({
            "name": "archived-paid-original.png", "mimeType": "image/png", "buffer": data,
        })
        await page.get_by_test_id("user-ref-chip").wait_for(timeout=15000)
        [source_id] = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
            .filter(shape => shape.type === 'image').map(shape => shape.id)""")
        endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={project}")
        asset_expr = """ids => ids.map(id => {
          const editor = window.__caEditor;
          const shape = editor.getShape(id);
          const asset = editor.getAsset(shape.props.assetId);
          return [id, shape.parentId, shape.props.assetId, asset.props.src];
        })"""
        [source_before] = await page.evaluate(asset_expr, [source_id])
        assert (await (await page.request.get(urljoin(app_url, source_before[3]))).body()) == data

        async def tool(name, arguments):
            calls[name] += 1
            response = await page.request.post(endpoint, data={"jsonrpc": "2.0", "id": sum(calls.values()),
                "method": "tools/call", "params": {"name": name, "arguments": arguments}}, timeout=35000)
            assert response.ok
            result = (await response.json())["result"]
            assert not result.get("isError"), result
            [text] = [item["text"] for item in result["content"] if item["type"] == "text"]
            return json.loads(text)

        board = (await tool("create_frame", {"name": "Today’s refill · Native scale study", "x": 1400, "y": 0,
                                             "width": PAGE, "height": PAGE}))["id"]

        async def place(view, box=None):
            x, y, right, bottom = view
            args = {"id": source_id, "frame": board, "x": x, "y": y, "width": right-x, "height": bottom-y}
            if box:
                args["crop"] = crop(box)
            return (await tool("place_image", args))["id"]

        full = await place((0, 0, PAGE, PAGE), (0, 0, PAGE, PAGE))
        veil = await place(WORKER, PAPER)
        worker = await place(TARGET, WORKER)
        ids = [source_id, full, veil, worker]
        saved_assets = await page.evaluate(asset_expr, ids)
        assert len({entry[2] for entry in saved_assets}) == 1
        assert all(entry[1] == board for entry in saved_assets[1:])
        await tool("focus", {"ids": [source_id, board]})
        export = await tool("export_artboard", {"id": board, "width": PAGE, "height": PAGE})
        output = await (await page.request.get(urljoin(app_url, export["url"]))).body()
        assert digest(output) == export["sha256"] and [export["width"], export["height"]] == [PAGE, PAGE]
        image = Image.open(BytesIO(output)).convert("L")
        assert image.size == (PAGE, PAGE)
        cup_height, worker_height = ink_height(image, CUP), ink_height(image, TARGET)
        assert cup_height == 388 and cup_height >= 3 * worker_height
        original_region = (WORKER[0], WORKER[1], TARGET[0] - 1, WORKER[3])
        assert image.crop(original_region).getextrema()[0] >= 75
        assert image.crop(PRINT).tobytes() == source_image.crop(PRINT).tobytes()
        assert image.crop(CUP).tobytes() == source_image.crop(CUP).tobytes()
        (OUTPUT / "native-size-study.png").write_bytes(output)
        endpoint_project = urljoin(app_url, f"/api/comfyart/projects/{project}")
        for _ in range(60):
            saved = await page.request.get(endpoint_project)
            project_snapshot = await saved.json() if saved.ok else {}
            stored = project_snapshot.get("document", {}).get("store", {})
            if all(item in stored for item in [board, *ids]):
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError(f"Native autosave did not persist the five shapes: {write_log}")
        (OUTPUT/"project-snapshot.json").write_text(json.dumps(project_snapshot, ensure_ascii=False) + "\n")
        console_errors = []
        page.on("pageerror", lambda error: console_errors.append(str(error)))
        reopened = app_url + "?" + urlencode({"project": project})
        await page.goto(reopened, wait_until="domcontentloaded")
        try:
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))",
                                         arg=[board, *ids], timeout=10000)
        except Exception:
            observation = await page.evaluate("""() => ({
              url: location.href, text: document.body.innerText.slice(0,1500),
              shapes: window.__caEditor?.getCurrentPageShapes().map(s => s.id)
            })""")
            (OUTPUT/"reopen-diagnostic.json").write_text(json.dumps({
                "observation": observation, "expected": [board, *ids], "console": console_errors, "writes": write_log,
            }, ensure_ascii=False) + "\n")
            raise
        await _bind_open_project(page)
        assert await page.evaluate(asset_expr, ids) == saved_assets
        await tool("focus", {"ids": [source_id, board]})
        await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
        await page.wait_for_function("""ids => ids.every(id => {
          const image = document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`);
          return image?.complete && image.naturalWidth > 0;
        })""", arg=ids)
        await page.screenshot(path=OUTPUT/"reopened-native-scale.png")
        second = await tool("export_artboard", {"id": board, "width": PAGE, "height": PAGE})
        assert digest(await (await page.request.get(urljoin(app_url, second["url"]))).body()) == digest(output)
        assert not mock_ws["quotes"] and not mock_ws["submits"]
        evidence = {
            "pins": PINS, "source": ORIGINAL_SHA, "export": digest(output), "pixels": [PAGE, PAGE],
            "threshold_gray_below": 75, "original_ink_heights_px": [388, 193],
            "derived_ink_heights_px": [cup_height, worker_height], "derived_ratio": cup_height / worker_height,
            "source_regions": {"cup": CUP, "worker_and_sugar": WORKER, "paper": PAPER, "title": PRINT},
            "worker_target": TARGET, "active_layers": ids[1:], "same_native_asset": True,
            "title_and_cup_pixels_unchanged": True, "reopened_same_1x_png": True,
            "supplier_quotes": 0, "supplier_submits": 0, "external_cost_usd": "0",
            "mcp_calls": calls, "remaining_visual_hold": "Only one hand is distinguishable",
        }
        (OUTPUT/"receipt.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
