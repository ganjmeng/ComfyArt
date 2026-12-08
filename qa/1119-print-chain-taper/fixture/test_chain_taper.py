"""Verify a reversible print opacity taper on paid-source pixels in native Chromium."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from playwright.async_api import async_playwright

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws
from test_skill_e2e_portrait_studio import ws_forward


CASE = json.loads(Path(__file__).with_name("case.json").read_text())
OUT = Path(os.environ["PRINT_QA_OUT"])
WIDTH, HEIGHT = CASE["output_pixels"]
PATCH_X, PATCH_Y, PATCH_W, PATCH_H = CASE["print_patch_xywh"]
WHOLE = {"left": 0, "top": 0, "right": 1, "bottom": 1}

STATE = """ids => Object.fromEntries(ids.map(id => {
  const e = window.__caEditor, s = e.getShape(id), p = s.props;
  const a = p.assetId && e.getAsset(p.assetId);
  return [id, {type:s.type,parent:s.parentId,x:s.x,y:s.y,w:p.w,h:p.h,crop:p.crop || null,
    asset:a ? {id:a.id,src:a.props.src} : null}];
}))"""


def digest(data):
    return sha256(data).hexdigest()


def decode(data, size, mode):
    with Image.open(BytesIO(data)) as image:
        assert image.format == "PNG" and image.size == size
        return np.array(image.convert(mode))


def distance_field():
    xs = np.arange(PATCH_X, PATCH_X + PATCH_W)
    ys = np.arange(PATCH_Y, PATCH_Y + PATCH_H)
    centers = [np.interp(ys, [point[0] for point in path], [point[1] for point in path]) for path in CASE["necklace_paths_yx"]]
    distance = np.minimum.reduce([np.abs(xs[None, :] - center[:, None]) for center in centers])
    return distance, centers


def make_taper(old):
    prior = decode(old, (PATCH_W, PATCH_H), "RGBA")
    distance, centers = distance_field()
    start, finish = CASE["taper_zero_distance"], CASE["taper_end_distance"]
    fraction = np.clip((distance - start) / (finish - start), 0, 1)
    opacity = fraction**2 * (3 - 2 * fraction)
    taper = prior.copy()
    taper[:, :, 3] = np.rint(prior[:, :, 3] * opacity).astype(np.uint8)
    assert np.array_equal(taper[:, :, :3], prior[:, :, :3])
    assert np.all(taper[:, :, 3] <= prior[:, :, 3])
    changed = taper[:, :, 3] != prior[:, :, 3]
    assert np.any(changed) and not np.any(changed & ((distance >= finish) | (prior[:, :, 3] == 0)))
    stream = BytesIO()
    Image.fromarray(taper, "RGBA").save(stream, format="PNG")
    return stream.getvalue(), changed, distance, centers


def crop(array, xyxy):
    x0, y0, x1, y1 = xyxy
    return array[y0:y1, x0:x1]


def print_extent(rgb):
    r, g, b = crop(rgb, CASE["bright_ink_roi"]).astype(np.int16).transpose(2, 0, 1)
    y, x = np.where((r >= 100) & (g >= 120) & (b >= 125) & (15 < b - r) & (b - r < 120))
    return [int(np.ptp(np.quantile(axis, [.01, .99]).round())) for axis in (x, y)]


def seam_proxy(rgb, baseline, distance):
    # Residual luma removes actual paid fabric and necklace edges from the measurement.
    region = (slice(PATCH_Y, PATCH_Y + PATCH_H), slice(PATCH_X, PATCH_X + PATCH_W))
    delta = rgb[region].astype(float) - baseline[region].astype(float)
    horizontal_step = np.abs(np.diff(delta @ np.array([.2126, .7152, .0722]), axis=1))
    lo, hi = CASE["analysis_distance"]
    y0, y1 = CASE["analysis_rows_y"]
    ys = np.arange(PATCH_Y, PATCH_Y + PATCH_H)[:, None]
    region_of_interest = (distance[:, :-1] >= lo) & (distance[:, :-1] <= hi) & (ys >= y0) & (ys < y1)
    values = horizontal_step[region_of_interest]
    return {"samples": int(values.size), "p90": round(float(np.percentile(values, 90)), 3),
            "p95": round(float(np.percentile(values, 95)), 3)}


def review_sheet(lovart, before, after, spans, steps):
    panels = [(lovart, "Lovart · archived original", f"100% crop | ink {spans['lovart'][0]} × {spans['lovart'][1]}")]
    for image, label, key in [(before, "ComfyArt · prior layer", "prior"), (after, "ComfyArt · tapered layer", "tapered")]:
        width, height = spans[key]
        panels.append((image, label, f"100% crop | ink {width} × {height} | seam P90 {steps[key]['p90']:.1f}"))
    lx, ty, rx, by = CASE["closeup_1x_roi"]
    w, h = rx - lx, by - ty
    sheet = Image.new("RGB", (w * len(panels) + 56, h + 64), "#eff0ed")
    draw = ImageDraw.Draw(sheet)
    heading = ImageFont.truetype("DejaVuSans-Bold.ttf", 15)
    note = ImageFont.truetype("DejaVuSans.ttf", 12)
    for index, (image, title, meta) in enumerate(panels):
        x = 14 + index * (w + 14)
        draw.text((x, 10), title, font=heading, fill="#162131")
        draw.text((x, 30), meta, font=note, fill="#36475b")
        sheet.paste(Image.fromarray(crop(image, (lx, ty, rx, by))), (x, 50))
    sheet.save(OUT / "comparison-100pct.png", optimize=True)


async def test_taper_restores_print_without_touching_protected_regions(app_url, mock_ws, ws_forward):
    assert os.environ.get("GATE") == "1" and os.environ["WAVESPEED_API_KEY"] == "mock-not-a-real-key"
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins == CASE["pins"]
    source = Path(os.environ["PRINT_QA_SUPPLIER"]).read_bytes()
    old_layer = Path(os.environ["PRINT_QA_PRIOR_LAYER"]).read_bytes()
    left = Path(os.environ["PRINT_QA_LOVART"]).read_bytes()
    assert digest(source) == CASE["supplier_sha256"] and digest(old_layer) == CASE["prior_layer_sha256"] and digest(left) == CASE["lovart_sha256"]
    new_layer, patch_changes, distance, centers = make_taper(old_layer)
    (OUT / "tapered-editable-layer.png").write_bytes(new_layer)
    write_settings(**{"enable-mcp": True})
    count = Counter()
    blocked = []
    result = {"verified": False, "pins": pins, "scope": CASE["scope"]}

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=os.environ["PRINT_QA_CHROMIUM"])
        context = await browser.new_context(viewport={"width": 1440, "height": 1010}, service_workers="block", accept_downloads=True)

        async def reject_external(route):
            blocked.append(urlsplit(route.request.url).hostname)
            await route.abort()

        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), reject_external)
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')")
        try:
            project = "cloth-print-chain-taper"
            await page.goto(app_url + f"?project={project}&new=1")
            await page.wait_for_function("() => !!window.__caEditor")
            bound, _ = await _bind_open_project(page)
            assert bound == project

            async def upload(filename, data):
                old_ids = await page.evaluate("()=>window.__caEditor.getCurrentPageShapes().map(s=>s.id)")
                await page.locator('.ca-composer__foot input[type="file"]').set_input_files({
                    "name": filename, "mimeType": "image/png", "buffer": data,
                })
                await page.wait_for_function("old=>window.__caEditor.getCurrentPageShapes().some(s=>s.type==='image'&&!old.includes(s.id))",
                                             arg=old_ids, timeout=15000)
                [identifier] = await page.evaluate("old=>window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image'&&!old.includes(s.id)).map(s=>s.id)", old_ids)
                snap = (await page.evaluate(STATE, [identifier]))[identifier]
                url = urljoin(app_url, snap["asset"]["src"])
                assert urlsplit(url).netloc == urlsplit(app_url).netloc
                received = await page.request.get(url)
                assert received.ok and await received.body() == data
                return identifier, url

            async def tool(name, args):
                assert name in {"create_frame", "place_image", "export_artboard", "delete_shapes", "focus"}
                count[name] += 1
                response = await page.request.post(urljoin(app_url, f"/api/comfyart/mcp?project={project}"), data={
                    "jsonrpc": "2.0", "id": sum(count.values()), "method": "tools/call", "params": {"name": name, "arguments": args},
                }, timeout=38000)
                assert response.ok
                body = (await response.json())["result"]
                assert not body.get("isError"), (name, body)
                return json.loads(body["content"][0]["text"])

            supplier, supplier_url = await upload("supplier-original.png", source)
            board = (await tool("create_frame", {"name": "Clothing swap · independent print taper", "x": 1000, "y": 0,
                                                 "width": WIDTH, "height": HEIGHT}))["id"]
            original_h, original_w = 2224, 1664
            margin = (original_h - original_w * HEIGHT / WIDTH) / 2
            sized = (await tool("place_image", {"id": supplier, "frame": board, "x": 0, "y": 0, "width": WIDTH, "height": HEIGHT,
                                                "crop": {"left": 0, "top": margin / original_h, "right": 1, "bottom": 1 - margin / original_h}}))["id"]

            async def place_layer(identifier):
                return (await tool("place_image", {"id": identifier, "frame": board, "x": PATCH_X, "y": PATCH_Y,
                                                   "width": PATCH_W, "height": PATCH_H, "crop": WHOLE}))["id"]

            async def export():
                info = await tool("export_artboard", {"id": board, "width": WIDTH, "height": HEIGHT})
                assert info["id"] == board and info["status"] == "done"
                url = urljoin(app_url, info["url"])
                assert urlsplit(url).netloc == urlsplit(app_url).netloc
                response = await page.request.get(url)
                data = await response.body()
                assert response.ok and digest(data) == info["sha256"]
                decode(data, (WIDTH, HEIGHT), "RGB")
                return data

            baseline = await export()
            assert digest(baseline) == CASE["baseline_sha256"]
            old_source, old_url = await upload("original-garment-print-layer.png", old_layer)
            original_placed = await place_layer(old_source)
            before = await export()
            assert digest(before) == CASE["prior_export_sha256"]
            new_source, new_url = await upload("tapered-editable-layer.png", new_layer)
            photos = [supplier, sized, old_source, new_source]
            photos_before = await page.evaluate(STATE, photos)
            await tool("delete_shapes", {"ids": [original_placed]})
            tapered = await place_layer(new_source)
            assert await page.evaluate(STATE, photos) == photos_before
            tracked = [supplier, sized, board, old_source, new_source, tapered]
            state = await page.evaluate(STATE, tracked)
            after = await export()

            before_rgb, baseline_rgb, after_rgb = [decode(media, (WIDTH, HEIGHT), "RGB") for media in (before, baseline, after)]
            lovart_rgb = decode(left, (WIDTH, HEIGHT), "RGB")
            changed = np.any(before_rgb != after_rgb, axis=2)
            expected = np.zeros((HEIGHT, WIDTH), dtype=bool)
            expected[PATCH_Y:PATCH_Y + PATCH_H, PATCH_X:PATCH_X + PATCH_W] = patch_changes
            outside = int(np.count_nonzero(changed & ~expected))
            assert outside == 0 and np.any(changed)
            rows = np.arange(PATCH_Y, PATCH_Y + PATCH_H)
            width = CASE["necklace_protection_half_width"]
            chain_diff = sum(int(changed[rows, np.rint(center).astype(int) + offset].sum())
                             for center in centers for offset in range(-width, width + 1))
            cloth_diff = sum(int(crop(changed, box).sum()) for box in CASE["protected_fabric_rois"])
            assert chain_diff == cloth_diff == 0
            spans = {key: print_extent(rgb) for key, rgb in [("lovart", lovart_rgb), ("prior", before_rgb), ("tapered", after_rgb)]}
            steps = {key: seam_proxy(rgb, baseline_rgb, distance) for key, rgb in [("prior", before_rgb), ("tapered", after_rgb)]}
            result.update(bright_ink_spans_1pct_99pct=spans, patch_luma_step_proxy=steps,
                          protected_necklace_pixels_changed=chain_diff, protected_fabric_pixels_changed=cloth_diff,
                          outside_taper_mask_pixels_changed=outside, changed_pixels=int(changed.sum()))
            assert spans == {"lovart": [223, 135], "prior": [218, 128], "tapered": [218, 128]}, spans
            assert steps["tapered"]["p90"] < 0.5 * steps["prior"]["p90"], steps
            (OUT / "exact-tapered-portrait.png").write_bytes(after)
            review_sheet(lovart_rgb, before_rgb, after_rgb, spans, steps)

            backend = urljoin(app_url, f"/api/comfyart/projects/{project}")
            for _ in range(80):
                reply = await page.request.get(backend)
                snapshot = await reply.json() if reply.ok else {}
                store = (snapshot.get("document") or {}).get("store", {})
                if all(item in store for item in tracked) and original_placed not in store:
                    break
                await page.wait_for_timeout(150)
            else:
                raise AssertionError("tapered editable layer was not persisted")
            (OUT / "project-snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
            project = "cloth-print-chain-taper-reopen"
            opened = await page.request.put(urljoin(app_url, f"/api/comfyart/projects/{project}"),
                                            data={"snapshot": snapshot, "name": "Clothing swap · independent print taper", "covers": []})
            assert opened.ok
            await page.goto(app_url + f"?project={project}")
            await page.wait_for_function("ids=>ids.every(id=>window.__caEditor?.getShape(id))", arg=tracked, timeout=18000)
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=16000)
            bound, _ = await _bind_open_project(page)
            assert bound == project and await page.evaluate(STATE, tracked) == state
            for url, data in ((supplier_url, source), (old_url, old_layer), (new_url, new_layer)):
                proof = await page.request.get(url)
                assert proof.ok and await proof.body() == data
            await tool("focus", {"ids": [board]})
            await page.wait_for_function("""ids=>ids.every(id=>{
                const i=document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`);
                return i?.complete&&i.naturalWidth>0;
            })""", arg=[sized, tapered], timeout=14000)
            await page.screenshot(path=OUT / "native-reopened.jpg", type="jpeg", quality=89, animations="disabled")
            await page.locator(".ca-top").get_by_role("button", name="Export", exact=True).click()
            modal = page.locator(".ca-modal").filter(has_text="Export options")
            await modal.get_by_role("button", name="1x", exact=True).click()
            async with page.expect_download() as request:
                await modal.get_by_role("button", name="Export", exact=True).click()
            download = await (await request.value).path()
            assert download and download.read_bytes() == after
            await tool("delete_shapes", {"ids": [tapered]})
            await place_layer(old_source)
            assert await export() == before
            assert not blocked and not mock_ws["quotes"] and not mock_ws["submits"]
            result.update(verified=True, supplier_sha256=digest(source), prior_export_sha256=digest(before),
                          restored_prior_export_sha256=digest(before), tapered_export_sha256=digest(after),
                          baseline_sha256=digest(baseline), tapered_layer_sha256=digest(new_layer), output_pixels=[WIDTH, HEIGHT],
                          unchanged_overlay_rgb=True, retained_editable_layer=True, reopened_1x_same_bytes=True,
                          provider_quotes=0, provider_tasks=0, new_spend_usd="0")
        finally:
            result.update(tool_calls=count, blocked=blocked)
            (OUT / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            if not result["verified"]:
                await page.screenshot(path=OUT / "diagnostic.jpg", type="jpeg", timeout=5000)
            await browser.close()
