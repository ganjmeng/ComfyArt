"""Replay two Morning Isle layouts from the same paid-stage board pixels."""
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageChops
from playwright.async_api import TimeoutError as BrowserTimeout, async_playwright, expect

from ComfyArt.api import mcp_commands

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

OUT = Path(os.environ["MORNING_OUT"])
PAID = Path(os.environ["MORNING_RIGHT"])
LEFT = Path(os.environ["MORNING_LEFT"])
LAYOUT = json.loads(Path(__file__).with_name("layout.json").read_text())
COLORS = LAYOUT["colors"]
FONT = "Noto Sans CJK SC, sans-serif"
PROJECT = "morning-isle-b-mobile-label-review"
BASE_WIDE_SHA = "6239e43a9795869c89247e35200aca5633bbb4fa1ce9c56ef2497439d40ccf75"
TOOLS = frozenset({"add_shape", "add_text", "create_frame", "export_artboard", "focus", "place_image", "update_shapes"})
INSPECT = """ids => {
  const editor = window.__caEditor;
  return Object.fromEntries(ids.map(id => {
    const shape = editor.getShape(id);
    if (!shape) return [id, null];
    const asset = shape.props.assetId ? editor.getAsset(shape.props.assetId) : null;
    return [id, {type: shape.type, parent: shape.parentId, x: shape.x, y: shape.y,
      w: shape.props.w, h: shape.props.h, crop: shape.props.crop || null,
      text: shape.props.text || null, asset: asset ? {id: asset.id, src: asset.props.src} : null}];
  }));
}"""


def digest(data):
    return sha256(data).hexdigest()


def inspect_png(data, pixels):
    with Image.open(BytesIO(data)) as image:
        assert image.format == "PNG" and list(image.size) == list(pixels)
        return image.convert("RGB")


def ratio(foreground, background):
    def luminance(value):
        channels = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [channel / 12.92 if channel <= .04045 else ((channel + .055) / 1.055) ** 2.4 for channel in channels]
        return sum(channel * weight for channel, weight in zip(linear, (.2126, .7152, .0722), strict=True))

    dark, light = sorted((luminance(foreground), luminance(background)))
    return round((light + .05) / (dark + .05), 2)


def audit(section, baseline, final, states, labels):
    before = inspect_png(baseline, section["pixels"])
    after = inspect_png(final, section["pixels"])
    x, y, w, h = section["photo"]
    photo = (x, y, x + w, y + h)
    after_photo = after.crop(photo)
    assert ImageChops.difference(before.crop(photo), after_photo).getbbox() is None
    assert max(channel[1] - channel[0] for channel in after_photo.getextrema()) > 175
    delta = ImageChops.difference(before, after)
    result = {}
    for key, text, px, py, width, size, color, _ in section["text"]:
        shape = states[labels[key]]
        min_x, min_y = round(shape["x"]), round(shape["y"])
        max_x = round(shape["x"] + shape["w"])
        max_y = min(after.height, math.ceil(shape["y"] + size * 1.3 * len(text.splitlines())))
        assert [min_x, min_y, shape["w"]] == [px, py, width], (key, shape)
        assert min_x >= 0 and min_y >= 0 and max_x <= after.width and max_y <= after.height, (key, shape)
        local = delta.crop((min_x, min_y, max_x, max_y)).getbbox()
        assert local is not None, (key, shape)
        left, top, right, bottom = local
        assert right < width and bottom <= max_y - min_y, (key, local, shape)
        measured = bottom - top
        assert measured >= min(11, size // 2), (key, measured)
        foreground = COLORS[color]
        background = COLORS["accent"] if key == "cta" else COLORS["paper"]
        contrast = ratio(foreground, background)
        assert contrast >= 4.5, (key, contrast)
        result[key] = {"text": text, "ink_bounds": [left + min_x, top + min_y, right + min_x, bottom + min_y],
                       "ink_height": measured, "declared_color_contrast": contrast}
    # Compare the unbroken painted CTA background to its own text bounds, with a visible inset.
    bx, by, bw, bh = section["cta_bounds"]
    tx, ty, tr, tb = result["cta"]["ink_bounds"]
    assert bx + 12 <= tx < tr <= bx + bw - 12
    assert by + 5 <= ty < tb <= by + bh - 5
    preview_width = section["preview_width"]
    factor = preview_width / after.width
    preview_size = (preview_width, round(after.height * factor))
    preview = ImageChops.difference(before.resize(preview_size, Image.Resampling.LANCZOS),
                                   after.resize(preview_size, Image.Resampling.LANCZOS))
    for key, record in result.items():
        left, top, right, bottom = record["ink_bounds"]
        visible = preview.crop((math.floor(left * factor), math.floor(top * factor),
                                math.ceil(right * factor), math.ceil(bottom * factor)))
        strongest = ImageChops.lighter(ImageChops.lighter(*visible.split()[:2]), visible.split()[2])
        ink = strongest.point(lambda channel: 255 if channel >= 30 else 0).getbbox()
        assert ink is not None
        record["preview_ink_height"] = ink[3] - ink[1]
    assert result["cta"]["preview_ink_height"] >= 12
    assert result["subtitle"]["preview_ink_height"] >= 12
    return result


async def test_morning_isle_comps_preserve_b_crop_and_reopen(app_url, mock_ws, ws_forward):
    paid = PAID.read_bytes()
    left = LEFT.read_bytes()
    assert digest(paid) == LAYOUT["source_sha256"]
    assert digest(left) == LAYOUT["lovart_sha256"]
    inspect_png(paid, LAYOUT["source_pixels"])
    inspect_png(left, LAYOUT["lovart_pixels"])
    crop_left, crop_top, crop_right, crop_bottom = LAYOUT["crop"]
    bl, bt, br, bb = LAYOUT["b_product_roi"]
    assert crop_left <= bl < br <= crop_right and crop_top <= bt < bb <= crop_bottom
    write_settings(**{"enable-mcp": True})
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1580, "height": 1020}, service_workers="block", accept_downloads=True)
        blocked = []
        async def abort_external(route):
            blocked.append(urlsplit(route.request.url).hostname)
            await route.abort()

        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), abort_external)
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(app_url + f"?project={PROJECT}&new=1")
            await page.wait_for_function("() => !!window.__caEditor")
            await page.wait_for_function("() => !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            project, _ = await _bind_open_project(page)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files({
                "name": PAID.name, "mimeType": "image/png", "buffer": paid,
            })
            await expect(page.locator(".tl-image")).to_have_count(1, timeout=15000)
            [source_id] = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                .filter(shape => shape.type === 'image').map(shape => shape.id)""")
            source = (await page.evaluate(INSPECT, [source_id]))[source_id]
            url = urljoin(app_url, source["asset"]["src"])
            assert urlsplit(url).netloc == urlsplit(app_url).netloc
            download = await page.request.get(url)
            assert download.ok and await download.body() == paid
            endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={project}")
            calls = Counter()

            async def tool(name, arguments):
                assert name in TOOLS
                calls[name] += 1
                response = await page.request.post(endpoint, data={"jsonrpc": "2.0", "id": sum(calls.values()),
                    "method": "tools/call", "params": {"name": name, "arguments": arguments}}, timeout=35000)
                assert response.ok, name
                rpc = await response.json()
                assert "result" in rpc, (name, rpc)
                result = rpc["result"]
                assert not result.get("isError"), (name, result)
                return json.loads(result["content"][0]["text"])

            async def export(frame, dimensions):
                width, height = dimensions
                result = await tool("export_artboard", {"id": frame, "width": width, "height": height})
                assert result["id"] == frame and result["status"] == "done"
                response = await page.request.get(urljoin(app_url, result["url"]))
                data = await response.body()
                assert response.ok and digest(data) == result["sha256"]
                inspect_png(data, dimensions)
                return data

            sw, sh = LAYOUT["source_pixels"]
            crop = {"left": crop_left / sw, "top": crop_top / sh, "right": crop_right / sw, "bottom": crop_bottom / sh}
            boards = {}
            tracked = [source_id]
            for name, layout in LAYOUT["frames"].items():
                width, height = layout["pixels"]
                x, y = layout["origin"]
                frame = (await tool("create_frame", {"name": f"晨屿咖啡 B · {name}",
                    "x": x, "y": y, "width": width, "height": height}))["id"]
                tracked.append(frame)

                async def rectangle(bounds, color):
                    x, y, w, h = bounds
                    result = await tool("add_shape", {"kind": "rect", "frame": frame, "x": x, "y": y,
                                                       "width": w, "height": h, "fill": COLORS[color]})
                    tracked.append(result["id"])

                await rectangle([0, 0, width, height], "paper")
                for rule in layout["rules"]:
                    await rectangle(rule, "rule")
                await rectangle(layout["cta_bounds"], "accent")
                px, py, pw, ph = layout["photo"]
                assert pw * (crop_bottom - crop_top) == ph * (crop_right - crop_left)
                photo = (await tool("place_image", {"id": source_id, "frame": frame, "x": px, "y": py,
                    "width": pw, "height": ph, "crop": crop}))["id"]
                tracked.append(photo)
                baseline = await export(frame, layout["pixels"])
                labels = {}
                for key, text, tx, ty, tw, size, color, weight in layout["text"]:
                    labels[key] = (await tool("add_text", {"frame": frame, "text": text, "x": tx, "y": ty,
                        "width": tw, "font_size": size, "font": FONT, "color": COLORS[color], "align": "center" if key == "cta" else "left"}))["id"]
                    await page.evaluate("""([id,weight]) => { window.__caEditor.updateShape({id,type:'ca-text',props:{weight}}); }""",
                                        [labels[key], weight])
                tracked.extend(labels.values())
                await tool("focus", {"ids": [frame]})
                await page.evaluate("() => document.fonts.ready")
                before = await page.evaluate(INSPECT, [photo, *labels.values()])
                assert before[photo]["asset"] == source["asset"]
                assert before[photo]["crop"] == {"topLeft": {"x": crop["left"], "y": crop["top"]},
                                                "bottomRight": {"x": crop["right"], "y": crop["bottom"]}}
                for key, text, *_ in layout["text"]:
                    entry = before[labels[key]]
                    assert entry["type"] == "ca-text" and entry["parent"] == frame and entry["text"] == text
                await tool("update_shapes", {"updates": [{"id": labels["cta"], "text": "立即尝鲜 / Taste"}]})
                assert (await page.evaluate(INSPECT, [labels["cta"]]))[labels["cta"]]["text"] == "立即尝鲜 / Taste"
                await tool("update_shapes", {"updates": [{"id": labels["cta"], "text": "立即尝鲜"}]})
                output = await export(frame, layout["pixels"])
                if name == "wide":
                    assert digest(output) == BASE_WIDE_SHA
                (OUT / f"morning-isle-b-{name}.png").write_bytes(output)
                audited = audit(layout, baseline, output, before, labels)
                boards[name] = {"frame": frame, "photo": photo, "editable_text_count": len(labels), "pixels": layout["pixels"],
                                "photo_pixels_untouched_by_text": True, "photo_crop_in_original": LAYOUT["crop"],
                                "cta_bounds": layout["cta_bounds"], "preview_width": layout["preview_width"],
                                "text_audit": audited, "export_sha256": digest(output)}

            state_before = await page.evaluate(INSPECT, tracked)
            backend = urljoin(app_url, f"/api/comfyart/projects/{project}")
            for _ in range(100):
                response = await page.request.get(backend)
                assert response.ok
                snapshot = await response.json()
                if all(identity in snapshot["document"]["store"] for identity in tracked):
                    break
                await page.wait_for_timeout(150)
            else:
                raise AssertionError("The editable artboards were not saved")
            (OUT / "project-snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
            ws_forward.clear()
            mcp_commands._pages.clear()
            await page.goto(app_url + f"?project={project}")
            try:
                await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))", arg=tracked, timeout=15000)
            except BrowserTimeout:
                actual = await page.evaluate(INSPECT, tracked)
                diagnostic = {"project": project, "page_url": page.url, "saved_count": len(tracked),
                              "visible_count": sum(bool(value) for value in actual.values()),
                              "alerts": await page.locator(".ca-toast,[role=alert]").all_inner_texts()}
                (OUT / "reopen-diagnostic.json").write_text(json.dumps(diagnostic, indent=2) + "\n")
                raise
            await _bind_open_project(page)
            await page.evaluate("() => document.fonts.ready")
            state_after = await page.evaluate(INSPECT, tracked)
            for key, old in state_before.items():
                new = state_after[key]
                if old["type"] == "ca-text":
                    old = {key: value for key, value in old.items() if key != "h"}
                    new = {key: value for key, value in new.items() if key != "h"}
                assert old == new, (key, old, new)
            assert await (await page.request.get(url)).body() == paid
            for record in boards.values():
                assert digest(await export(record["frame"], record["pixels"])) == record["export_sha256"]
                await page.evaluate("id => window.__caEditor.select(id).getSelectedShapeIds()", record["frame"])
                await page.locator(".ca-top").get_by_role("button", name="Export", exact=True).click()
                dialog = page.locator(".ca-modal").filter(has_text="Export options")
                await dialog.get_by_role("button", name="1x", exact=True).click()
                async with page.expect_download() as pending:
                    await dialog.get_by_role("button", name="Export", exact=True).click()
                downloaded = await (await pending.value).path()
                assert downloaded and digest(downloaded.read_bytes()) == record["export_sha256"]
                record["reopened_png_same_bytes"] = True
                record["reopened_toolbar_1x_same_bytes"] = True
            await tool("focus", {"ids": [record["frame"] for record in boards.values()]})
            await page.evaluate("() => { window.__caEditor.selectNone(); }")
            await page.wait_for_timeout(450)
            await page.screenshot(path=OUT / "morning-isle-reopened-artboards.jpg", type="jpeg", quality=89, animations="disabled")
            assert not blocked and not mock_ws["quotes"] and not mock_ws["submits"]
            receipt = {
                "pins": json.loads(os.environ["MORNING_PINS"]), "scope": "stage-B native mobile bottle-label emphasis from the previously paid A/B/C board",
                "comfyart_paid_board_derivative_sha256": digest(paid), "lovart_historical_board_sha256": digest(left),
                "paid_source_same_bytes_after_reopen": True, "all_native_shapes_restored": True,
                "cta_edit_and_restore_verified": True, "cta_is_static_visual": True, "historical_direction_mutations": 0, "supplier_native_final_observed": False,
                "supplier_quotes": 0, "supplier_submits": 0, "new_provider_cost_usd": "0",
                "baseline_desktop_bytes_unchanged": True,
                "frames": boards, "tool_calls": calls,
            }
            (OUT / "native-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        finally:
            await browser.close()
