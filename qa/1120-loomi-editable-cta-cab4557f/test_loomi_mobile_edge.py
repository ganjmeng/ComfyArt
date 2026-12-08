"""Measure a larger native Loomi CTA under fixed right-rail and lower-overlay stress."""

from hashlib import sha256
from io import BytesIO
import json
from math import ceil
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageChops, ImageDraw
from playwright.async_api import async_playwright

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


PINS = ["cab4557fec223042f625e2ec28fa5f4b2fe2d815", "83f6015edc36081c3ca34f221c6553316a8434b0",
        "bfb5aa1fd3ef4ba5900bf351c91148741928fe20"]
SIZE = (1152, 2048)
RAIL = 16
SHIRT = (126, 590, 890, 1520)
TOP_COPY = (96, 70, 1056, 390)
BOTTOM_COPY = (170, 1772, 992, 1918)
OLD = {"top": (96, 70, 960, 320), "side": (884, 1248, 234, 468), "bottom": (96, 1675, 960, 320)}
HEADER_CROP_BOTTOM = 1160
CTA = (697, 1525, 372, 88)
CTA_INK_WINDOW = (705, 1530, 1061, 1607)
CTA_TEXT = "进直播间看"
PRICE_PREFIX = (884, 1248, 1118, 1512)
ALT_FOOTER = (55, 1470, 588, 196)
SOURCES = {
    "background": ((1536, 2752), "056c5e2e249019582376a204dd17ab486431a308daf64284417341229c30fbb2"),
    "top": ((1920, 640), "7abbd83fa0b428114a6e8d9bd887551bec6240983bbde1dd3f521a4e6eaa5c3d"),
    "side": ((1024, 2048), "4fe4fe746af7746f6f0f996c1056a9ba24b42abee936819048ebb05bf1952017"),
    "bottom": ((1920, 640), "ce57b1608c54e6bc8ddbc7be3ea6a1f142ff6b7dd0c29e3f54d267c5a25194a7"),
}
BASE_SHA = "7580a9c0dc3899ab88797e43f9faa96a5b8b89e9736a50eae06b5428341ffa5d"
ORIGINAL_COMPOSITE_SHA = "118b05170b904ddcfc72895d3b05892df099b358fde035ff1fd3922d9f9ebfe7"
PROJECT = "loomi-expanded-cta-qa"
WHOLE = {"left": 0, "top": 0, "right": 1, "bottom": 1}
BOARD_ORIGIN = (2800, 0)


def digest(raw):
    return sha256(raw).hexdigest()


def mobile_ink(image, search_box, width):
    scale = width / SIZE[0]
    scaled = image.resize((width, round(SIZE[1] * scale)), Image.Resampling.LANCZOS)
    x0, y0, x1, y1 = [round(value * scale) for value in search_box]
    # The ivory CTA is lighter in green and blue than the gold rule and burgundy plate.
    ink = []
    for row in range(y0, y1):
        for column in range(x0, x1):
            r, g, b = scaled.getpixel((column, row))
            if r >= 220 and g >= 180 and 112 <= b <= 218:
                ink.append((column, row))
    assert ink
    xs, ys = zip(*ink, strict=True)
    cutoff = ceil(scaled.height * 0.8)
    return scaled, {"search_box_xyxy": [x0, y0, x1, y1], "ink_bbox_xyxy": [min(xs), min(ys), max(xs) + 1, max(ys) + 1],
                    "ink_height_px": max(ys) - min(ys) + 1, "ink_count": len(ink),
                    "ink_in_simulated_right_rail": sum(val >= width - RAIL for val in xs),
                    "ink_in_simulated_lower_fifth": sum(val >= cutoff for val in ys),
                    "ink_in_either_overlay": sum(x >= width - RAIL or y >= cutoff for x, y in ink),
                    "lower_overlay_begins_at_px": cutoff,
                    "cta_clearance_above_lower_overlay_px": cutoff - max(ys) - 1,
                    "cta_clearance_from_right_rail_px": width - RAIL - max(xs) - 1}


def measure(out, before, after, bare):
    assert ImageChops.difference(bare, after).crop(SHIRT).getbbox() is None
    assert ImageChops.difference(before, after).crop(SHIRT).getbbox() is None
    change = ImageChops.difference(before, after)
    assert change.getbbox()
    assert change.crop(PRICE_PREFIX).getbbox() is None
    assert all(change.crop(region).getbbox() is None for region in (TOP_COPY, BOTTOM_COPY))
    mask = Image.new("1", SIZE)
    draw = ImageDraw.Draw(mask)
    for x, y, w, h in (OLD["side"], CTA):
        draw.rectangle((x, y, x + w - 1, y + h - 1), fill=1)
    assert ImageChops.composite(Image.new("RGB", SIZE), change, mask).getbbox() is None
    report = {}
    x, y, w, _ = OLD["side"]
    old_window = (x + w * .07, y + w * 1.16, x + w * .93, y + w * 1.34)
    for width in (320, 390):
        before_view, before_ink = mobile_ink(before, old_window, width)
        after_view, after_ink = mobile_ink(after, CTA_INK_WINDOW, width)
        assert before_ink["ink_in_simulated_right_rail"] == after_ink["ink_in_simulated_right_rail"] == 0
        assert before_ink["ink_in_either_overlay"] == 0
        assert after_ink["ink_in_either_overlay"] == 0, after_ink
        assert after_ink["ink_height_px"] > before_ink["ink_height_px"], (before_ink, after_ink)
        assert after_ink["cta_clearance_from_right_rail_px"] > before_ink["cta_clearance_from_right_rail_px"]
        report[str(width)] = {"before": before_ink, "after": after_ink, "rail_px": RAIL}
        for key, image in (("before", before_view), ("after", after_view)):
            image.save(out / f"{width}-{key}-scene.jpg", quality=94, optimize=True)
            # The mask only annotates the screenshot. Exported PNG evidence stays full-width.
            draw = ImageDraw.Draw(image)
            draw.rectangle((width - RAIL, 0, width - 1, image.height - 1), fill="#1d2229")
            draw.rectangle((0, report[str(width)][key]["lower_overlay_begins_at_px"], width - 1, image.height - 1), fill="#1d2229")
            image.save(out / f"{width}-{key}-stress.jpg", quality=94, optimize=True)
    return report


def measure_footer_alternative(out, primary, alternate):
    difference = ImageChops.difference(primary, alternate)
    assert difference.getbbox() is not None
    x, y, w, h = CTA
    assert all(difference.crop(box).getbbox() is None for box in (SHIRT, TOP_COPY, PRICE_PREFIX, (x, y, x+w, y+h)))
    allowed = Image.new("1", SIZE)
    draw = ImageDraw.Draw(allowed)
    for x, y, w, h in (OLD["bottom"], ALT_FOOTER):
        draw.rectangle((x, y, x+w-1, y+h-1), fill=1)
    assert ImageChops.composite(Image.new("RGB", SIZE), difference, allowed).getbbox() is None

    def footer_window(slot):
        x, y, w, _ = slot
        factor = w / SOURCES["bottom"][0][0]
        return (x + 290*factor, y + 222*factor, x + 1630*factor, y + 413*factor)

    proof = {}
    for width in (320, 390):
        _, before = mobile_ink(primary, footer_window(OLD["bottom"]), width)
        view, after = mobile_ink(alternate, footer_window(ALT_FOOTER), width)
        assert before["ink_in_either_overlay"] == before["ink_count"]
        assert after["ink_in_either_overlay"] == 0
        draw = ImageDraw.Draw(view)
        draw.rectangle((width - RAIL, 0, width - 1, view.height - 1), fill="#1d2229")
        draw.rectangle((0, after["lower_overlay_begins_at_px"], width - 1, view.height - 1), fill="#1d2229")
        view.save(out / f"{width}-footer-alternative-stress.jpg", quality=94, optimize=True)
        proof[str(width)] = {"before": before, "after": after}
    return proof


async def test_native_loomi_mobile_larger_editable_cta(app_url, mock_ws, ws_forward):
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins == PINS
    paths = {role: Path(os.environ["LOOMI_STICKERS"]) / f"{role}-native-sticker.png" for role in OLD}
    paths = {"background": Path(os.environ["LOOMI_BG"]), **paths}
    out = Path(os.environ["LOOMI_OUT"])
    use_alt_footer = os.environ.get("LOOMI_FOOTER_OPTION") == "1"
    write_settings(**{"enable-mcp": True})
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1512, "height": 960}, locale="en-US",
                                            reduced_motion="reduce", service_workers="block", accept_downloads=True)
        external = []

        async def deny_external(route):
            external.append(urlsplit(route.request.url).netloc)
            await route.abort()

        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), deny_external)
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("""
          localStorage.setItem('comfyart.lang', 'en');
          localStorage.setItem('comfyart.theme', 'light');
          localStorage.setItem('comfyart.e2e', '1');
        """)
        await page.goto(app_url + f"?project={PROJECT}&new=1")
        await page.wait_for_function("() => !!window.__caEditor")
        await page.wait_for_function("() => !new URL(location.href).searchParams.has('new')")
        await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
        project, _ = await _bind_open_project(page)
        rpc = urljoin(app_url, f"/api/comfyart/mcp?project={project}")
        calls = []

        async def tool(name, arguments):
            calls.append(name)
            response = await page.request.post(rpc, data={"jsonrpc": "2.0", "id": len(calls), "method": "tools/call",
                                                           "params": {"name": name, "arguments": arguments}})
            assert response.ok
            result = (await response.json())["result"]
            assert not result.get("isError"), result
            [content] = result["content"]
            return json.loads(content["text"])

        async def read_sha(url):
            full_url = urljoin(app_url, url)
            assert urlsplit(full_url).netloc == urlsplit(app_url).netloc
            response = await page.request.get(full_url, max_redirects=0)
            assert response.ok
            return await response.body()

        originals = {}
        for role, path in paths.items():
            size, expected = SOURCES[role]
            raw = path.read_bytes()
            assert digest(raw) == expected
            with Image.open(BytesIO(raw)) as image:
                assert image.format == "PNG" and image.size == size
                if role != "background":
                    assert image.mode == "RGBA"
            filename = f"frozen-loomi-{role}.png"
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(
                {"name": filename, "mimeType": "image/png", "buffer": raw})
            await page.wait_for_function("""name => {
              const e = window.__caEditor;
              return e.getCurrentPageShapes().some(s => s.type === 'image' &&
                    e.getAsset(s.props.assetId)?.props.name === name);
            }""", arg=filename)
            asset = await page.evaluate("""name => {
              const e = window.__caEditor;
              const shape = e.getCurrentPageShapes().find(s => s.type === 'image' &&
                            e.getAsset(s.props.assetId)?.props.name === name);
              const asset = e.getAsset(shape.props.assetId);
              return {shape: shape.id, url: asset.props.src};
            }""", filename)
            assert digest(await read_sha(asset["url"])) == expected
            originals[role] = asset

        board = (await tool("create_frame", {"name": "Loomi · editable CTA study", "x": BOARD_ORIGIN[0], "y": BOARD_ORIGIN[1],
                                            "width": SIZE[0], "height": SIZE[1]}))["id"]

        async def place(role, box, crop):
            x, y, w, h = box
            return (await tool("place_image", {"id": originals[role]["shape"], "frame": board, "x": x,
                                               "y": y, "width": w, "height": h, "crop": crop}))["id"]

        async def export():
            answer = await tool("export_artboard", {"id": board, "width": SIZE[0], "height": SIZE[1], "background": False})
            assert answer["status"] == "done" and [answer["width"], answer["height"]] == list(SIZE)
            raw = await read_sha(answer["url"])
            assert digest(raw) == answer["sha256"]
            with Image.open(BytesIO(raw)) as image:
                assert image.format == "PNG" and image.size == SIZE
                assert image.getchannel("A").getextrema() == (255, 255)
                return digest(raw), image.convert("RGB"), raw

        original_width, original_height = SOURCES["background"][0]
        trim = (1 - original_width * SIZE[1] / SIZE[0] / original_height) / 2
        backdrop = await place("background", (0, 0, *SIZE), {**WHOLE, "top": trim, "bottom": 1 - trim})
        bare_sha, bare, _ = await export()
        assert bare_sha == BASE_SHA
        stickers = {role: await place(role, box, WHOLE) for role, box in OLD.items()}
        before_sha, before, _ = await export()
        assert before_sha == ORIGINAL_COMPOSITE_SHA
        sx, sy, sw, sh = OLD["side"]
        fraction = HEADER_CROP_BOTTOM / SOURCES["side"][0][1]
        header = await place("side", (sx, sy, sw, sh * fraction), {**WHOLE, "bottom": fraction})
        x, y, w, h = CTA
        plate = (await tool("add_shape", {"frame": board, "kind": "rect", "x": x, "y": y, "width": w, "height": h,
                                         "fill": "#730c1c", "stroke": "#eabb5b"}))["id"]
        label = (await tool("add_text", {"frame": board, "text": CTA_TEXT, "x": x + 8, "y": y + 8,
                                         "width": w - 16, "font_size": 56, "font": "Noto Sans CJK SC, sans-serif",
                                         "color": "#ffe7a3", "align": "center"}))["id"]
        await page.evaluate("""([plate,label]) => {
            const editor = window.__caEditor;
            editor.updateShapes([
              {id:plate,type:'ca-shape',props:{radius:44,strokeWidth:4,strokeAlign:'inside'}},
              {id:label,type:'ca-text',props:{weight:700}}
            ]);
        }""", [plate, label])
        await page.evaluate("() => document.fonts.ready")

        async def set_reflow(active):
            await tool("update_shapes", {"updates": [
                {"id": stickers["side"], "opacity": int(not active)},
                *({"id": identity, "opacity": int(active)} for identity in (header, plate, label)),
            ]})

        await set_reflow(True)
        after_sha, after, after_raw = await export()
        await set_reflow(False)
        assert (await export())[0] == before_sha
        await set_reflow(True)
        assert (await export())[2] == after_raw
        mobile = measure(out, before, after, bare)
        primary_sha = after_sha
        footer = None
        if use_alt_footer:
            async def move_footer(slot):
                x, y, width, height = slot
                await tool("update_shapes", {"updates": [{"id": stickers["bottom"], "x": BOARD_ORIGIN[0] + x,
                    "y": BOARD_ORIGIN[1] + y, "width": width, "height": height}]})

            await move_footer(ALT_FOOTER)
            after_sha, alternate, alternate_raw = await export()
            footer = measure_footer_alternative(out, after, alternate)
            await move_footer(OLD["bottom"])
            assert (await export())[2] == after_raw
            await move_footer(ALT_FOOTER)
            assert (await export())[2] == alternate_raw
            after_raw = alternate_raw

        async def positions():
            return await page.evaluate("""items => Object.fromEntries(Object.entries(items).map(([key, id]) => {
                const s = window.__caEditor.getShape(id);
                return [key, [s.x, s.y, s.props.w, s.props.h, s.props.assetId, s.opacity, s.props.text]];
            }))""", {"background": backdrop, **stickers})

        after_positions = await positions()
        boxes = {**OLD, "bottom": ALT_FOOTER} if use_alt_footer else OLD
        assert {role: row[:4] for role, row in after_positions.items() if role != "background"} == {
            role: list(box) for role, box in boxes.items()
        }
        assert after_positions["side"][5] == 0
        endpoint = urljoin(app_url, f"/api/comfyart/projects/{project}")
        for _ in range(100):
            response = await page.request.get(endpoint)
            assert response.ok
            records = (await response.json())["document"]["store"]
            updated = records.get(label, {})
            footer_y = records.get(stickers["bottom"], {}).get("y")
            if (updated.get("props", {}).get("text") == CTA_TEXT
                    and records.get(stickers["side"], {}).get("opacity") == 0 and footer_y == boxes["bottom"][1]):
                break
            await page.wait_for_timeout(120)
        else:
            raise AssertionError("The new side-sticker slot did not persist")
        ws_forward.clear()
        mcp_commands._pages.clear()
        await page.goto(app_url + f"?project={project}")
        await page.wait_for_function("() => !!window.__caEditor")
        await _bind_open_project(page)
        assert await positions() == after_positions
        reopened_label = await page.evaluate("id => window.__caEditor.getShape(id)", label)
        assert reopened_label["type"] == "ca-text" and reopened_label["props"]["text"] == CTA_TEXT
        for role, asset in originals.items():
            assert digest(await read_sha(asset["url"])) == SOURCES[role][1]
        reopened_sha, _, reopened_png = await export()
        assert reopened_sha == after_sha
        await tool("focus", {"ids": [board]})
        await page.evaluate("() => { window.__caEditor.zoomToSelection({animation: {duration: 0}}); }")
        await page.wait_for_function("""ids => ids.every(id => {
            const image = document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`);
            return image?.complete && image.naturalWidth > 0;
        })""", arg=[backdrop, stickers["top"], stickers["bottom"], header])
        await page.screenshot(path=out / "reopened-native-scene.jpg", type="jpeg", quality=87)
        await page.locator(".ca-top").get_by_role("button", name="Export", exact=True).click()
        dialog = page.locator(".ca-modal").filter(has_text="Export options")
        await dialog.get_by_role("button", name="1x", exact=True).click()
        async with page.expect_download() as pending:
            await dialog.get_by_role("button", name="Export", exact=True).click()
        assert (await (await pending.value).path()).read_bytes() == after_raw
        assert not external and not mock_ws["quotes"] and not mock_ws["submits"]
        (out / "loomi-mobile-reflow-1x.png").write_bytes(reopened_png)
        result = {"pins": pins, "scope": "editable CTA, 16 CSS px right rail and lower 20% simulated overlay",
                  "source_sha256": {role: props[1] for role, props in SOURCES.items()}, "pixels": SIZE,
                  "background_export_sha256": bare_sha, "prior_export_sha256": before_sha,
                  "reframed_export_sha256": after_sha, "reopened_export_sha256": reopened_sha,
                  "shirt_box_xyxy": SHIRT, "changed_shirt_pixels": 0, "changes_outside_moved_sticker_slots": 0,
                  "protected_top_copy_xyxy": TOP_COPY, "preserved_original_price_prefix_xyxy": PRICE_PREFIX,
                  "changed_top_copy_pixels": 0, "footer_retains_current_slot": not use_alt_footer,
                  "primary_cta_only_export_sha256": primary_sha, "toolbar_original_bytes_equal": True,
                  "restore_and_reapply_bytes_equal": True,
                  "before_boxes_xywh": OLD, "cta_pill_xywh": CTA, "cta_substitutes_raster_copy": CTA_TEXT,
                  "header_source_crop_ymax": HEADER_CROP_BOTTOM, "independent_editable_text": True,
                  "preserves_complete_hidden_sticker": True, "mobile": mobile,
                  "footer_alternative_xywh": ALT_FOOTER if use_alt_footer else None,
                  "footer_alternative_mobile": footer,
                  "paid_original_size_hold": True, "provider_quotes": 0, "provider_submissions": 0,
                  "external_browser_requests": 0, "new_cost_usd": 0, "native_calls": calls,
                  "image_sha256": {file.name: digest(file.read_bytes()) for file in sorted(out.glob("*.jpg"))}}
        (out / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
