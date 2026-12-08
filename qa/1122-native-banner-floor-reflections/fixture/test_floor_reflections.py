"""Render, reopen and remove bounded native floor paths from the paid-source full-figure banner."""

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
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws
from test_skill_e2e_portrait_studio import ws_forward


ROOT = Path(__file__).resolve().parent.parent
CASE = json.loads((ROOT / "case.json").read_text())
OUT = Path(os.environ["FLOOR_NATIVE_OUT"])
WIDTH, HEIGHT = CASE["output_pixels"]

CAPTURE = """ids => Object.fromEntries(ids.map(id => {
    const e = window.__caEditor;
    const s = structuredClone(e.getShape(id));
    if (s.type === 'ca-text') delete s.props.h;
    return [id, s];
}))"""


def digest(data):
    return sha256(data).hexdigest()


def pixels(png, size):
    with Image.open(BytesIO(png)) as image:
        assert image.format == "PNG" and image.size == size
        return np.array(image.convert("RGB"))


def luminance_percentiles(rgb, area, size):
    box = tuple(round(value * size / WIDTH) for value in area)
    left, top, right, bottom = box
    y_prime = rgb[top:bottom, left:right, :].astype(float) @ np.array([0.2126, 0.7152, 0.0722])
    return [round(float(value), 2) for value in np.percentile(y_prime, [50, 90])]


async def test_reversible_floor_reflections_on_full_figure(app_url, mock_ws, ws_forward):
    assert os.environ.get("GATE") == "1" and os.environ["WAVESPEED_API_KEY"] == "mock-not-a-real-key"
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins == CASE["pins"]
    write_settings(**{"enable-mcp": True})
    snapshot = json.loads(Path(os.environ["FLOOR_BASE_SNAPSHOT"]).read_text())
    stored = snapshot["document"]["store"]
    prior_shapes = [entry["id"] for entry in stored.values() if entry.get("typeName") == "shape"]
    [board] = [entry["id"] for entry in stored.values() if entry.get("type") == "frame"]
    count = Counter()
    blocked = []
    evidence = {"verified": False, "pins": pins, "scope": CASE["scope"]}

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1512, "height": 960}, locale="en-US", service_workers="block", accept_downloads=True,
        )

        async def no_media(route):
            if route.request.method == "POST" and "/wavespeed/run" in route.request.url:
                blocked.append("unexpected supplier route")
                return await route.abort()
            await route.continue_()

        await context.route("**/*", no_media)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
        try:
            assets = [entry for entry in stored.values() if entry.get("typeName") == "asset"]
            assert len(assets) == len(CASE["source_files"]) == 2
            raw_files = {}
            for role, (filename, expected) in CASE["source_files"].items():
                data = Path(os.environ[f"FLOOR_{role.upper()}"]).read_bytes()
                assert digest(data) == expected
                [asset] = [entry["props"] for entry in assets if entry["props"]["name"] == filename]
                local_import = await page.request.post(urljoin(app_url, "/api/upload/image"), multipart={
                    "image": {"name": filename, "mimeType": "image/png", "buffer": data}, "subfolder": "comfyart", "type": "input",
                })
                assert local_import.ok
                raw_files[role] = (urljoin(app_url, asset["src"]), data)

            async def open_snapshot(project, document):
                response = await page.request.put(urljoin(app_url, f"/api/comfyart/projects/{project}"),
                                                  data={"snapshot": document, "name": "星穹剑姬 · 可编辑地面反光", "covers": []})
                assert response.ok
                await page.goto(app_url + f"?project={project}")
                await page.wait_for_function("ids => ids.every(id=>window.__caEditor?.getShape(id))", arg=prior_shapes, timeout=18000)
                await page.locator(".lm-loader").wait_for(state="hidden", timeout=16000)
                await page.evaluate("() => document.fonts.ready")
                bound, _ = await _bind_open_project(page)
                assert bound == project

            project = "xingqiong-floor-reflections"
            await open_snapshot(project, snapshot)

            async def tool(name, args):
                assert name in {"add_shape", "export_artboard", "delete_shapes"}
                count[name] += 1
                endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={project}")
                reply = await page.request.post(endpoint, data={
                    "jsonrpc": "2.0", "id": sum(count.values()), "method": "tools/call",
                    "params": {"name": name, "arguments": args},
                }, timeout=38000)
                assert reply.ok
                payload = await reply.json()
                result = payload.get("result") or {}
                assert result.get("content") and not result.get("isError"), (name, payload)
                [item] = [entry for entry in result["content"] if entry["type"] == "text"]
                return json.loads(item["text"])

            async def export():
                info = await tool("export_artboard", {"id": board, "width": WIDTH, "height": HEIGHT, "background": False})
                assert info["id"] == board and [info["width"], info["height"]] == [WIDTH, HEIGHT]
                file = await page.request.get(urljoin(app_url, info["url"]))
                data = await file.body()
                assert file.ok and digest(data) == info["sha256"]
                return info, data

            _, baseline = await export()
            assert digest(baseline) == CASE["base_png_sha256"]
            saved_before = await page.evaluate(CAPTURE, prior_shapes)

            gradient_layers = []
            for layer in CASE["layers"]:
                geometry = dict(zip(("x", "y", "width", "height"), layer["box"], strict=True))
                identity = (await tool("add_shape", {"frame": board, "kind": "rect", "fill": "#191026", **geometry}))["id"]
                gradient_layers.append(identity)
                await page.evaluate("""([id,path,stops])=>{
                    window.__caEditor.updateShape({id,type:'ca-shape',props:{kind:'path',d:path,fillType:'linear',angle:0,
                          stroke:'',stops:stops.map(([offset,color])=>({offset,color}))}});
                }""", [identity, layer["path"], layer["stops"]])
            assert await page.evaluate(CAPTURE, prior_shapes) == saved_before
            info, reflection = await export()
            base_rgb = pixels(baseline, (WIDTH, HEIGHT))
            reflection_rgb = pixels(reflection, (WIDTH, HEIGHT))
            mask = np.any(base_rgb != reflection_rgb, axis=2)
            ys, xs = np.where(mask)
            affected = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
            bounds = CASE["allowed_pixel_changes"]
            assert all(affected[i] >= bounds[i] for i in (0, 1))
            assert all(affected[i] <= bounds[i] for i in (2, 3))
            lower_original = luminance_percentiles(base_rgb, CASE["lower_left_roi"], WIDTH)
            lower_reflection = luminance_percentiles(reflection_rgb, CASE["lower_left_roi"], WIDTH)
            dark_original = luminance_percentiles(base_rgb, CASE["copy_backdrop_roi"], WIDTH)
            dark_reflection = luminance_percentiles(reflection_rgb, CASE["copy_backdrop_roi"], WIDTH)
            small = [np.array(Image.fromarray(data).resize((400, 225), Image.Resampling.LANCZOS)) for data in (base_rgb, reflection_rgb)]
            mobile_lower = [luminance_percentiles(data, CASE["lower_left_roi"], 400) for data in small]
            mobile_dark = [luminance_percentiles(data, CASE["copy_backdrop_roi"], 400) for data in small]
            report = {"lower_left_1x_before_after": [lower_original, lower_reflection], "copy_backdrop_1x_before_after": [dark_original, dark_reflection],
                      "lower_left_400px_before_after": mobile_lower, "copy_backdrop_400px_before_after": mobile_dark}
            evidence.update(luminance_y_prime_p50_p90=report, changed_pixel_bounds=affected, changed_pixel_count=int(mask.sum()))
            (OUT / "xingqiong-native-floor-reflections-2048x1152.png").write_bytes(reflection)
            protected = {label: int(mask[y0:y1, x0:x1].sum()) for label, (x0, y0, x1, y1) in {
                "text": CASE["copy_pixels_xyxy"], "full_visible_figure": CASE["previous_visible_figure_xyxy"],
                "sword_tip": CASE["sword_tip_probe_xyxy"], "entire_right_field": [1100, 0, WIDTH, HEIGHT],
            }.items()}
            assert protected == dict.fromkeys(protected, 0), protected
            assert lower_reflection[1] - lower_original[1] >= CASE["minimum_lower_roi_p90_gain"], report
            assert mobile_lower[1][1] - mobile_lower[0][1] >= CASE["minimum_lower_roi_p90_gain"], report
            assert dark_reflection == dark_original and mobile_dark[0] == mobile_dark[1], report
            evidence.update(protected_pixels_changed=protected, sword_tip_original_xy=CASE["prior_sword_tip_xy"],
                            sword_tip_bottom_margin_px=round(HEIGHT - CASE["prior_sword_tip_xy"][1], 2))

            history = prior_shapes + gradient_layers
            state = await page.evaluate(CAPTURE, history)
            backend = urljoin(app_url, f"/api/comfyart/projects/{project}")
            for _ in range(80):
                response = await page.request.get(backend)
                save = await response.json() if response.ok else {}
                document = (save.get("document") or {}).get("store", {})
                if all(identity in document for identity in history) and all(document[layer]["props"]["kind"] == "path" for layer in gradient_layers):
                    break
                await page.wait_for_timeout(150)
            else:
                raise AssertionError("floor reflection paths were not persisted")
            (OUT / "project-snapshot.json").write_text(json.dumps(save, ensure_ascii=False, indent=2) + "\n")
            project = "xingqiong-floor-reflections-reopened"
            await open_snapshot(project, save)
            await page.wait_for_function("ids => ids.every(id=>window.__caEditor?.getShape(id))", arg=history, timeout=18000)
            assert await page.evaluate(CAPTURE, history) == state
            for url, data in raw_files.values():
                proof = await page.request.get(url)
                assert proof.ok and await proof.body() == data

            await page.evaluate("""id=>{const editor=window.__caEditor;editor.select(id);
                    editor.zoomToSelection({animation:{duration:0}});}""", board)
            art_images = [identity for identity, item in saved_before.items() if item["type"] == "image" and item["parentId"] == board]
            await page.wait_for_function("""ids=>ids.every(id=>{
                const image=document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`);
                return image?.complete&&image.naturalWidth>0;
            })""", arg=art_images, timeout=14000)
            await page.evaluate("() => document.fonts.ready")
            await page.screenshot(path=OUT / "native-floor-reopened.png")
            await page.locator(".ca-top").get_by_role("button", name="Export", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="Export options")
            await dialog.get_by_role("button", name="1x", exact=True).click()
            async with page.expect_download() as request:
                await dialog.get_by_role("button", name="Export", exact=True).click()
            download = await (await request.value).path()
            assert download and download.read_bytes() == reflection

            await tool("delete_shapes", {"ids": gradient_layers})
            await page.wait_for_function("ids => ids.every(id=>!window.__caEditor?.getShape(id))", arg=gradient_layers)
            assert await page.evaluate(CAPTURE, prior_shapes) == saved_before
            _, restored = await export()
            assert restored == baseline
            assert not blocked and not mock_ws["quotes"] and not mock_ws["submits"]
            evidence.update(verified=True, output_pixels=[WIDTH, HEIGHT], baseline_sha256=digest(baseline),
                            native_sha256=info["sha256"], restored_sha256=digest(restored),
                            source_sha256={role: digest(data) for role, (_, data) in raw_files.items()},
                            native_reopened_1x_byte_equal=True, all_prior_shapes_unchanged=True,
                            editable_floor_paths=gradient_layers, original_sword_and_figure_preserved=True,
                            turning_pose_and_sword_trajectory_status="hold", supplier_quotes=0, supplier_submits=0,
                            external_provider_requests=0, supplier_fees_usd="0")
        finally:
            evidence.update(tool_calls=count, blocked=blocked)
            (OUT / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
            if not evidence["verified"]:
                await page.screenshot(path=OUT / "diagnostic.png", timeout=5000)
            await browser.close()
