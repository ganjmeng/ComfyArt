"""Restore the paid clothing portrait at exact 3:4 with the shared native tools."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit

import numpy as np
from PIL import Image
from playwright.async_api import async_playwright, expect

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

OUT = Path(os.environ["CLOTHING_QA_OUT"])
LEFT = Path(os.environ["CLOTHING_QA_LEFT"])
RIGHT = Path(os.environ["CLOTHING_QA_FIRST_PAID"])
CASE = json.loads(Path(__file__).with_name("contract.json").read_text())
PROJECT = "clothing-exact-portrait-review"
TOOLS = {"create_frame", "place_image", "export_artboard", "focus"}
STATE = """ids => {
  const editor = window.__caEditor;
  return Object.fromEntries(ids.map(id => {
    const shape = editor.getShape(id);
    const asset = shape.props.assetId ? editor.getAsset(shape.props.assetId) : null;
    return [id, { type: shape.type, parent: shape.parentId, x: shape.x, y: shape.y,
      w: shape.props.w, h: shape.props.h, crop: shape.props.crop || null,
      asset: asset ? {id: asset.id, src: asset.props.src} : null }];
  }));
}"""


def digest(data):
    return sha256(data).hexdigest()


def check_png(data, pixels):
    with Image.open(BytesIO(data)) as image:
        assert image.format == "PNG" and list(image.size) == pixels
        return image.convert("RGB")


def sampling_proof(original, output, source_crop):
    left, top, right, bottom = source_crop
    rendered = check_png(output, CASE["artboard_pixels"])
    expected = original.resize(
        rendered.size, resample=Image.Resampling.BILINEAR, box=(left, top, right, bottom),
    )
    delta = np.abs(np.asarray(rendered, dtype=np.int16) - np.asarray(expected, dtype=np.int16))
    estimates = {"whole": round(float(delta.mean()), 3)}
    for label, (lx, ty, rx, by) in CASE["comparison_regions_after_resize"].items():
        estimates[label] = round(float(delta[ty:by, lx:rx].mean()), 3)
    # Independent renderers can round sampling differently. Thresholds are in 8-bit codes.
    assert estimates["whole"] < 2, estimates
    assert max(estimates.values()) < 3, estimates
    return estimates


async def test_paid_clothing_source_exports_exact_portrait_and_reopens(app_url, mock_ws, ws_forward):
    pins = json.loads(os.environ["CLOTHING_QA_PINS"])
    assert pins == CASE["pins"]
    paths = {role: (RIGHT if role == "comfyart" else LEFT) / item["name"]
             for role, item in CASE["sources"].items()}
    for name, path in paths.items():
        data = path.read_bytes()
        item = CASE["sources"][name]
        assert digest(data) == item["sha256"]
        check_png(data, item["pixels"])
    supplier = paths["comfyart"].read_bytes()
    sw, sh = CASE["sources"]["comfyart"]["pixels"]
    width, height = CASE["artboard_pixels"]
    margin = (sh - sw * height / width) / 2
    crop = {"left": 0, "top": margin / sh, "right": 1, "bottom": 1 - margin / sh}
    physical_crop = [0, margin, sw, sh - margin]

    write_settings(**{"enable-mcp": True})
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1440, "height": 1010}, service_workers="block")
        blocked = []

        async def reject_external(route):
            blocked.append(urlsplit(route.request.url).hostname)
            await route.abort()

        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), reject_external)
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(app_url + f"?project={PROJECT}&new=1")
            await page.wait_for_function("() => !!window.__caEditor")
            project, _ = await _bind_open_project(page)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files({
                "name": paths["comfyart"].name, "mimeType": "image/png", "buffer": supplier,
            })
            await expect(page.locator(".tl-image")).to_have_count(1, timeout=15000)
            [source] = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                .filter(shape => shape.type === 'image').map(shape => shape.id)""")
            starting = (await page.evaluate(STATE, [source]))[source]
            original_url = urljoin(app_url, starting["asset"]["src"])
            assert urlsplit(original_url).netloc == urlsplit(app_url).netloc
            original_body = await page.request.get(original_url)
            assert original_body.ok and await original_body.body() == supplier

            endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={project}")
            calls = []

            async def tool(name, args):
                assert name in TOOLS
                calls.append(name)
                response = await page.request.post(endpoint, data={"jsonrpc": "2.0", "id": len(calls),
                    "method": "tools/call", "params": {"name": name, "arguments": args}}, timeout=35000)
                assert response.ok, name
                body = await response.json()
                assert "result" in body, (name, body)
                result = body["result"]
                assert not result.get("isError"), (name, result)
                return json.loads(result["content"][0]["text"])

            frame = (await tool("create_frame", {"name": "Clothing swap · exact 3:4 portrait", "x": 1000, "y": 0,
                                                 "width": width, "height": height}))["id"]
            derivative = (await tool("place_image", {"id": source, "frame": frame, "x": 0, "y": 0,
                                                     "width": width, "height": height, "crop": crop}))["id"]

            async def export():
                r = await tool("export_artboard", {"id": frame, "width": width, "height": height})
                assert r["status"] == "done" and r["id"] == frame
                url = urljoin(app_url, r["url"])
                assert urlsplit(url).netloc == urlsplit(app_url).netloc
                response = await page.request.get(url)
                data = await response.body()
                assert response.ok and digest(data) == r["sha256"]
                check_png(data, [width, height])
                return data

            tracked = [source, frame, derivative]
            before = await page.evaluate(STATE, tracked)
            assert before[source] == starting
            assert before[derivative]["asset"] == starting["asset"]
            assert before[derivative]["parent"] == frame
            assert before[derivative]["crop"] == {"topLeft": {"x": crop["left"], "y": crop["top"]},
                                                  "bottomRight": {"x": crop["right"], "y": crop["bottom"]}}
            children = await page.evaluate("id => window.__caEditor.getSortedChildIdsForParent(id)", frame)
            assert children == [derivative]
            first = await export()
            proof = sampling_proof(check_png(supplier, [sw, sh]), first, physical_crop)
            backend = urljoin(app_url, f"/api/comfyart/projects/{project}")
            await page.wait_for_function("""async ([url,ids]) => {
              const r = await fetch(url); if (!r.ok) return false;
              const data = await r.json();
              return ids.every(id => id in data.document.store);
            }""", arg=[backend, tracked], timeout=15000)
            ws_forward.clear()
            mcp_commands._pages.clear()
            await page.goto(app_url + f"?project={project}")
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))",
                                         arg=tracked, timeout=15000)
            await _bind_open_project(page)
            assert await page.evaluate(STATE, tracked) == before
            assert await (await page.request.get(original_url)).body() == supplier
            assert await export() == first
            await tool("focus", {"ids": [frame]})
            await page.evaluate("() => { window.__caEditor.selectNone(); }")
            await page.wait_for_timeout(450)
            await page.screenshot(path=OUT / "reopened-portrait.jpg", type="jpeg", quality=90, animations="disabled")
            assert not blocked and not mock_ws["quotes"] and not mock_ws["submits"]
            (OUT / "exact-portrait.png").write_bytes(first)
            receipt = {
                "pins": pins, "scope": CASE["scope"], "source": CASE["sources"]["comfyart"],
                "references_and_lovart_hashes_verified": True,
                "physical_source_crop": [round(v, 6) for v in physical_crop],
                "removed_source_pixels_each_end": round(margin, 6),
                "target_png_pixels": [width, height], "export_sha256": digest(first),
                "edit_layers": {"placed_original": 1, "added_text": 0, "garment_repairs": 0},
                "original_and_placement_share_asset": True, "original_after_reopen_sha256_same": True,
                "reopened_native_png_same_bytes": True,
                "source_crop_sampling_rgb_mean_abs_diff": proof,
                "provider_quotes": 0, "provider_tasks": 0, "new_provider_cost_usd": "0", "tool_calls": calls,
            }
            (OUT / "portrait-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        finally:
            await browser.close()
