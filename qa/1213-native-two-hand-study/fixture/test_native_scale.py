"""Replay the approved scale study and author a small editable far-hand trial."""
import asyncio
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode, urljoin, urlsplit

from PIL import Image, ImageChops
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
SCALE_STUDY_SHA = "a269ebe3d9febbd6cf84980ebc4fe767aac499fb9bad164bc4d5209079e7caba"
PAGE = 1024
CUP = (393, 390, 908, 801)
WORKER = (151, 570, 366, 793)
PAPER = (155, 287, 370, 510)
PRINT = (340, 152, 684, 266)
TARGET = (251, 646, 387, 787)
NEAR_HAND = (338, 704, 350, 716)
EDIT_REGION = (325, 705, 374, 732)
FAR_CONTACT = (355, 705, 373, 721)
CONTOUR_FILE = Path(__file__).with_name("contours.json")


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


async def test_native_second_hand_local_derivative(app_url, mock_ws, ws_forward):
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
    external = []
    async with async_playwright() as launcher:
        browser = await launcher.chromium.launch()
        context = await browser.new_context(viewport={"width": 1560, "height": 1080}, locale="en-US",
                                            service_workers="block", accept_downloads=True)
        async def deny_external(route):
            external.append(urlsplit(route.request.url).netloc)
            await route.abort()

        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), deny_external)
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
        await page.goto(app_url + "?project=naive-archived-native-grip&new=1")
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

        board = (await tool("create_frame", {"name": "今日续命 · 第二只手试画", "x": 1400, "y": 0,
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
        async def exact_export():
            result = await tool("export_artboard", {"id": board, "width": PAGE, "height": PAGE})
            url = urljoin(app_url, result["url"])
            assert urlsplit(url).netloc == urlsplit(app_url).netloc
            download = await page.request.get(url, max_redirects=0)
            assert download.ok
            raw = await download.body()
            assert digest(raw) == result["sha256"] and [result["width"], result["height"]] == [PAGE, PAGE]
            return raw

        baseline = await exact_export()
        assert digest(baseline) == SCALE_STUDY_SHA
        contours = json.loads(CONTOUR_FILE.read_text())
        # The public add_shape command supports primitives only. The authored Pen-format
        # contours use the native editor's shape model, the same format as the Path Editor.
        editable = await page.evaluate("""([frame, contours]) => {
            const editor = window.__caEditor;
            const shapes = contours.map((item, index) => {
                const coordinates = item.segments
                    .flatMap((segment) => segment.slice(1).filter((_, index) => index % 2 === 0));
                const altitudes = item.segments
                    .flatMap((segment) => segment.slice(1).filter((_, index) => index % 2 === 1));
                const x = Math.min(...coordinates), y = Math.min(...altitudes);
                const w = Math.max(...coordinates) - x, h = Math.max(...altitudes) - y;
                const length = (number) => Number(number.toFixed(6));
                const d = item.segments.map(([command, ...values]) =>
                    [command, ...values.map((value, pos) => length(pos % 2 ? (value-y)/h : (value-x)/w))].join(' ')
                ).join(' ');
                return {id: 'shape:grip-study-' + index, type: 'ca-shape', parentId: frame, x, y,
                    props: {kind: 'path', w, h, d, fill: item.fill, stroke: item.stroke,
                            strokeWidth: item.stroke_width},
                    meta: {label: item.label, provenance: 'manual_native_contour'}};
            });
            editor.createShapes(shapes);
            return shapes.map(shape => shape.id);
        }""", [board, contours])
        curve_signature = """ids => ids.map(id => {
            const e = window.__caEditor, s = e.getShape(id);
            return {type: s.type, parent: s.parentId, pos: [s.x, s.y],
                    path: s.props.d, kind: s.props.kind, fill: s.props.fill, stroke: s.props.stroke,
                    thickness: s.props.strokeWidth, editable: e.getShapeUtil(s).canEdit(s)};
        })"""
        vector_properties = await page.evaluate(curve_signature, editable)
        assert all(row["parent"] == board and row["editable"] and row["kind"] == "path" for row in vector_properties)
        output = await exact_export()
        with Image.open(BytesIO(baseline)) as before_png, Image.open(BytesIO(output)) as after_png:
            before_rgb, after_rgb = before_png.convert("RGB"), after_png.convert("RGB")
        change = ImageChops.difference(before_rgb, after_rgb)
        changed_bounds = change.getbbox()
        assert changed_bounds is not None
        assert all(actual >= edge for actual, edge in zip(changed_bounds[:2], EDIT_REGION[:2], strict=True))
        assert all(actual <= edge for actual, edge in zip(changed_bounds[2:], EDIT_REGION[2:], strict=True))
        assert change.crop(NEAR_HAND).getbbox() is None
        assert change.crop(FAR_CONTACT).getbbox() is not None
        assert change.crop(CUP).getbbox() is None and change.crop(PRINT).getbbox() is None
        red, green, blue = change.crop(EDIT_REGION).split()
        changed = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        pixel_count = changed.width * changed.height - changed.histogram()[0]
        ink_before = before_rgb.crop(FAR_CONTACT).convert("L").histogram()
        ink_after = after_rgb.crop(FAR_CONTACT).convert("L").histogram()
        assert sum(ink_after[:75]) > sum(ink_before[:75])
        image = after_rgb.convert("L")
        assert image.size == (PAGE, PAGE)
        cup_height, worker_height = ink_height(image, CUP), ink_height(image, TARGET)
        assert cup_height == 388 and cup_height >= 3 * worker_height
        original_region = (WORKER[0], WORKER[1], TARGET[0] - 1, WORKER[3])
        assert image.crop(original_region).getextrema()[0] >= 75
        assert image.crop(PRINT).tobytes() == source_image.crop(PRINT).tobytes()
        assert image.crop(CUP).tobytes() == source_image.crop(CUP).tobytes()
        (OUTPUT / "native-grip-study.png").write_bytes(output)
        endpoint_project = urljoin(app_url, f"/api/comfyart/projects/{project}")
        for _ in range(60):
            saved = await page.request.get(endpoint_project)
            project_snapshot = await saved.json() if saved.ok else {}
            stored = project_snapshot.get("document", {}).get("store", {})
            if all(item in stored for item in [board, *ids, *editable]):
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
                                         arg=[board, *ids, *editable], timeout=10000)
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
        assert await page.evaluate(curve_signature, editable) == vector_properties
        assert (await (await page.request.get(urljoin(app_url, source_before[3]))).body()) == data
        await tool("focus", {"ids": [source_id, board]})
        await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
        await page.wait_for_function("""ids => ids.every(id => {
          const image = document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`);
          return image?.complete && image.naturalWidth > 0;
        })""", arg=ids)
        await page.screenshot(path=OUTPUT/"reopened-native-grip.jpg", type="jpeg", quality=87)
        assert await exact_export() == output
        assert not mock_ws["quotes"] and not mock_ws["submits"] and not external
        evidence = {
            "scope": "manual editable far-hand study on the archived paid right original",
            "pins": PINS, "source": ORIGINAL_SHA, "scale_only_sha256": SCALE_STUDY_SHA,
            "export": digest(output), "pixels": [PAGE, PAGE],
            "threshold_gray_below": 75, "original_ink_heights_px": [388, 193],
            "derived_ink_heights_px": [cup_height, worker_height], "derived_ratio": cup_height / worker_height,
            "source_regions": {"cup": CUP, "worker_and_sugar": WORKER, "paper": PAPER, "title": PRINT},
            "worker_target": TARGET, "active_layers": ids[1:], "same_native_asset": True,
            "title_and_cup_pixels_unchanged": True, "reopened_same_1x_png": True,
            "near_hand_pixels_unchanged": True, "changed_pixels": pixel_count, "changed_bounds_xyxy": changed_bounds,
            "far_contact_dark_px": {"before": sum(ink_before[:75]), "after": sum(ink_after[:75])},
            "editable_native_path_shapes": len(editable), "vector_authoring": "fixture-only native editor API",
            "supplier_quotes": 0, "supplier_submits": 0, "external_cost_usd": "0", "external_browser_requests": 0,
            "mcp_calls": calls, "supplier_result_hold": True, "matching_lovart_artifact_available": False,
        }
        (OUTPUT/"receipt.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
