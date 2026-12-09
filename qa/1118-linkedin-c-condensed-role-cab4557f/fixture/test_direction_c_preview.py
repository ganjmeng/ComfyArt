"""Archive-only test of the native shared artboard and export tools."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
from itertools import groupby
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont
from playwright.async_api import async_playwright

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws
from test_skill_e2e_portrait_studio import ws_forward
from viewport_stress import check_viewport, comparison, line_boxes, lines_only_difference


CONFIG = json.loads(Path(__file__).with_name("layout.json").read_text())
PAID = Path(os.environ["ALEX_PAID_ORIGINAL"])
LOVART = Path(os.environ["ALEX_LOVART_ARCHIVE"])
OUT = Path(os.environ["ALEX_PREVIEW_OUT"])
WIDTH, HEIGHT = CONFIG["canvas"]
AVAILABLE = frozenset({"create_frame", "place_image", "add_text", "add_shape", "update_shapes", "focus", "export_artboard"})
STATE = """ids => {
  const editor = window.__caEditor;
  return Object.fromEntries(ids.map(id => {
    const s = editor.getShape(id);
    const a = s.props.assetId && editor.getAsset(s.props.assetId);
    const {w, h, text, font, size, weight, color, name, crop, fillType, stops} = s.props;
    return [id, {type:s.type, parent:s.parentId, x:s.x, y:s.y, w,
      h:s.type === 'ca-text' ? undefined : h, text, font, size, weight, color, name, crop,
      fillType, stops, asset:a ? {id:a.id, url:a.props.src, w:a.props.w, h:a.props.h} : null}];
  }));
}"""


def digest(blob):
    return sha256(blob).hexdigest()


def verify_original(filename, expected_sha, expected_pixels=None):
    data = filename.read_bytes()
    assert digest(data) == expected_sha
    with Image.open(BytesIO(data)) as image:
        if expected_pixels is not None:
            assert list(image.size) == expected_pixels
        image.verify()
    return data


def preview_with_avatar(image, crop, width):
    """Deliberately conservative visual stress, separate from the native PNG."""
    overlay = Image.new("1", image.size)
    ImageDraw.Draw(overlay).ellipse((24, 160, 404, 540), fill=1)
    image.paste((86, 108, 133), (0, 0, WIDTH, HEIGHT), overlay)
    image = image.crop((crop[0], 0, crop[1], HEIGHT))
    return image.resize((width, round(HEIGHT * width / image.width)), Image.Resampling.LANCZOS)


def luminance(rgb):
    def linear(channel):
        channel /= 255
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    return sum(weight * linear(channel) for weight, channel in zip((0.2126, 0.7152, 0.0722), rgb, strict=True))


def audit_pngs(clean, final, layout):
    before = Image.open(BytesIO(clean)).convert("RGB")
    after = Image.open(BytesIO(final)).convert("RGB")
    difference = ImageChops.difference(before, after)
    avatar = tuple(CONFIG["avatar_safe"])
    assert difference.crop(avatar).getbbox() is None
    avatar_rgb = ImageColor.getrgb(CONFIG["background"])
    area = (avatar[2] - avatar[0]) * (avatar[3] - avatar[1])
    assert after.crop(avatar).getcolors() == [(area, avatar_rgb)]

    crop = CONFIG["horizontal_crop_stress"]
    baseline = difference.copy()
    glyphs = []
    for line in layout:
        bounds = (line["x"], line["y"], line["x"] + line["width"], line["max_bottom"])
        region = difference.crop(bounds).getbbox()
        assert region, line["text"]
        box = tuple(v + bounds[i % 2] for i, v in enumerate(region))
        assert box[2] < bounds[2] - 4 and box[3] < bounds[3], (line["text"], box)
        assert crop[0] < box[0] < box[2] < crop[1], (line["text"], box)
        active_y = [y for y in range(box[1], box[3]) if difference.crop((box[0], y, box[2], y + 1)).getbbox()]
        lines = [[y for _, y in run] for _, run in groupby(enumerate(active_y), key=lambda item: item[1] - item[0])]
        assert len(lines) == line["text"].count("\n") + 1, (line["text"], lines)
        ink_rows = [difference.crop((box[0], run[0], box[2], run[-1] + 1)).getbbox() for run in lines]
        ink_rows = [(x0 + box[0], run[0], x1 + box[0], run[-1] + 1)
                    for (x0, _, x1, _), run in zip(ink_rows, lines, strict=True)]
        heights = [b - t for _, t, _, b in ink_rows]
        assert max(heights) <= line["size"] * 1.25, (line["text"], ink_rows)
        background_pixels = before.load()
        difference_pixels = difference.load()
        peak_background = max(luminance(background_pixels[x, y]) for y in range(box[1], box[3])
                              for x in range(box[0], box[2]) if any(difference_pixels[x, y]))
        contrast = (luminance(ImageColor.getrgb(line["color"])) + 0.05) / (peak_background + 0.05)
        assert contrast >= 4.5, (line["text"], contrast)
        projected = [round(min(heights) * width / (crop[1] - crop[0]), 2)
                     for width in CONFIG["mobile_preview_widths"]]
        floor = line.get("min_projected_ink_height_px", 4.5)
        assert min(projected) >= floor, (line["text"], projected, floor)
        glyphs.append({"copy": line["text"], "ink_bbox": box, "visual_line_ink_bboxes": ink_rows,
                       "minimum_mobile_ink_height_per_line_px": projected,
                       "target_ink_vs_brightest_background_ratio": round(contrast, 2),
                       "minimum_projected_ink_height_px": floor})
        baseline.paste((0, 0, 0), bounds)
    assert baseline.getbbox() is None, baseline.getbbox()

    left = Image.open(LOVART / "final-original.jpeg").convert("RGB")
    left.thumbnail((1020, 255), Image.Resampling.LANCZOS)
    right = after.resize((1020, 255), Image.Resampling.LANCZOS)
    comparison = Image.new("RGB", (1070, 610), "#eaf0f5")
    painter = ImageDraw.Draw(comparison)
    font = ImageFont.truetype("DejaVuSans.ttf", 18)
    painter.text((25, 12), "Lovart | historical C export | 4128 x 1024 JPEG", font=font, fill="#1b3047")
    comparison.paste(left, (25, 41))
    painter.text((25, 314), "ComfyArt | archive-derived C reference preview | 1584 x 396 PNG", font=font, fill="#1b3047")
    comparison.paste(right, (25, 343))
    comparison.save(OUT / "lovart-c-and-native-preview.jpg", quality=92)

    mobile = Image.new("RGB", (455, 335), "#eaf0f5")
    painter = ImageDraw.Draw(mobile)
    for width, top in ((390, 26), (320, 194)):
        painter.text((24, top - 9), f"{width} px stress crop with simulated avatar", font=font, fill="#1b3047")
        mobile.paste(preview_with_avatar(after.copy(), crop, width), (24, top + 20))
    mobile.save(OUT / "mobile-avatar-stress.jpg", quality=92)
    preview_with_avatar(after.copy(), (0, WIDTH), 1020).save(OUT / "desktop-avatar-stress.jpg", quality=92)
    return {"bounds": avatar, "pixels": area, "solid_rgb": avatar_rgb,
            "horizontal_crop_stress": crop, "mobile_preview_widths": CONFIG["mobile_preview_widths"],
            "glyphs": glyphs, "contains_printed_avatar": False}


def crop_anchors(audit):
    center_left, center_right = CONFIG["horizontal_crop_stress"]
    width = center_right - center_left
    leftmost = min(g["ink_bbox"][0] for g in audit["glyphs"])
    rightmost = max(g["ink_bbox"][2] for g in audit["glyphs"])
    starts = range(WIDTH - width + 1)
    passes = [x for x in starts if x <= leftmost and rightmost <= x + width]
    return {
        "crop_width": width,
        "anchor_positions_tested": len(starts),
        "anchor_positions_preserving_all_ink": len(passes),
        "first_and_last_passing_anchor": [passes[0], passes[-1]],
        "text_leftmost": leftmost,
        "text_rightmost": rightmost,
        "left_anchored_right_clearance_in_source_px": width - rightmost,
        "left_anchored_right_clearance_at_320px": round((width - rightmost) * 320 / width, 2),
    }


async def test_historic_c_native_preview_from_paid_direction_board(app_url, mock_ws, ws_forward):
    assert os.environ["GATE"] == "1" and os.environ["WAVESPEED_API_KEY"] == "mock-not-a-real-key"
    assert subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == CONFIG["pins"]
    assert CONFIG["right_direction_answer"] is None
    paid_bytes = verify_original(PAID, CONFIG["source_png_sha256"], CONFIG["source_pixels"])
    verify_original(LOVART / "question-card-2-selected.png", CONFIG["left_selected_screenshot_sha256"])
    verify_original(LOVART / "final-original.jpeg", CONFIG["left_final_jpeg_sha256"], CONFIG["left_final_pixels"])
    write_settings(**{"enable-mcp": True})
    receipt = {"scope": CONFIG["scope"], "right_direction_answer": None, "verified": False,
               "status": "HOLD", "actual_linkedin_geometry_checked": False, "final_delivery_accepted": False,
               "left_direction": CONFIG["left_direction"], "pins": CONFIG["pins"], "new_supplier_cost_usd": "0",
               "source_sha256": digest(paid_bytes), "source_crop_pixels": CONFIG["crop_in_source"]}
    calls = Counter()
    blocked = []
    async with async_playwright() as runtime:
        browser = await runtime.chromium.launch()
        context = await browser.new_context(viewport={"width": 1500, "height": 950}, locale="en-US",
                                            service_workers="block", accept_downloads=True)

        async def disallow_generation(route):
            if route.request.method == "POST" and "/wavespeed/run" in route.request.url:
                blocked.append("browser generation")
                await route.abort()
            else:
                await route.continue_()

        await context.route("**/*", disallow_generation)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(app_url + "?project=alex-c-viewport-role-preview&new=1")
            await page.wait_for_function("() => !!window.__caEditor")
            await page.wait_for_function("() => !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            project, _ = await _bind_open_project(page)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files({
                "name": "archived-paid-board.png", "mimeType": "image/png", "buffer": paid_bytes})
            await page.get_by_test_id("user-ref-chip").wait_for(timeout=15000)
            [source] = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                .filter(shape => shape.type === 'image').map(shape => shape.id)""")
            original = (await page.evaluate(STATE, [source]))[source]
            assets = await page.request.get(urljoin(app_url, original["asset"]["url"]))
            assert assets.ok and await assets.body() == paid_bytes
            endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={project}")

            async def call(name, arguments):
                assert name in AVAILABLE
                calls[name] += 1
                response = await page.request.post(endpoint, data={"jsonrpc": "2.0", "id": sum(calls.values()),
                        "method": "tools/call", "params": {"name": name, "arguments": arguments}}, timeout=35000)
                assert response.ok, (name, response.status)
                result = (await response.json())["result"]
                assert not result.get("isError"), (name, result)
                [text] = [item["text"] for item in result["content"] if item["type"] == "text"]
                return json.loads(text)

            async def export(frame):
                exported = await call("export_artboard", {"id": frame, "width": WIDTH, "height": HEIGHT})
                assert exported["id"] == frame and exported["status"] == "done"
                image = await page.request.get(urljoin(app_url, exported["url"]))
                data = await image.body()
                assert image.ok and digest(data) == exported["sha256"]
                with Image.open(BytesIO(data)) as pixels:
                    assert pixels.format == "PNG" and pixels.size == (WIDTH, HEIGHT)
                    pixels.verify()
                return data

            frame = (await call("create_frame", {"name": "Direction C · independent preview", "x": 1040, "y": 280,
                                                  "width": WIDTH, "height": HEIGHT}))["id"]

            async def rectangle(x, y, w, h, color):
                return (await call("add_shape", {"kind": "rect", "frame": frame, "x": x, "y": y,
                                                 "width": w, "height": h, "fill": color}))["id"]

            plate = await rectangle(0, 0, WIDTH, HEIGHT, CONFIG["background"])
            x, y, right, bottom = CONFIG["texture_box"]
            lx, ty, rx, by = CONFIG["crop_in_source"]
            sw, sh = CONFIG["source_pixels"]
            assert (right - x) * (by - ty) == (bottom - y) * (rx - lx)
            tile = (await call("place_image", {"id": source, "frame": frame, "x": x, "y": y,
                            "width": right - x, "height": bottom - y,
                            "crop": {"left": lx/sw, "top": ty/sh, "right": rx/sw, "bottom": by/sh}}))["id"]
            fade = await rectangle(x, y, right - x, bottom - y, CONFIG["background"])
            # Native vector paint and font weight follow the existing shared canvas shape model.
            await page.evaluate("""([id,stops])=>{
                window.__caEditor.updateShape({id,type:'ca-shape',props:{fillType:'linear',angle:0,stops}});
            }""", [fade, CONFIG["fade"]])
            accent = await rectangle(534, 292, 92, 3, "#3989a4")
            clean = await export(frame)
            text_ids = []
            for line in CONFIG["copy"]:
                text_ids.append((await call("add_text", {"frame": frame, "text": line["text"], "x": line["x"],
                    "y": line["y"], "width": line["width"], "font_size": line["size"],
                    "font": "DejaVu Sans, sans-serif", "color": line["color"], "align": "left"}))["id"])
            await page.evaluate("""id=>{
                window.__caEditor.updateShape({id,type:'ca-text',props:{weight:700}});
            }""", text_ids[1])
            await page.evaluate("() => document.fonts.ready")
            tracked = [source, frame, plate, tile, fade, accent, *text_ids]
            before = await page.evaluate(STATE, tracked)
            assert before[source] == original and before[tile]["asset"] == original["asset"]
            assert all(before[k]["type"] == "ca-text" and before[k]["parent"] == frame for k in text_ids)
            assert [before[k]["text"] for k in text_ids] == [line["text"] for line in CONFIG["copy"]]
            await call("update_shapes", {"updates": [{"id": text_ids[2], "text": "Alex Chen · QA"}]})
            assert (await page.evaluate(STATE, [text_ids[2]]))[text_ids[2]]["text"] == "Alex Chen · QA"
            await call("update_shapes", {"updates": [{"id": text_ids[2], "text": "Alex Chen"}]})
            baseline_payload = await export(frame)
            assert digest(baseline_payload) == CONFIG["baseline_sha256"]
            baseline_audit = audit_pngs(clean, baseline_payload, CONFIG["copy"])
            baseline_offsets = crop_anchors(baseline_audit)
            assert baseline_offsets["anchor_positions_preserving_all_ink"] < baseline_offsets["anchor_positions_tested"]
            (OUT / "direction-c-mobile-baseline.png").write_bytes(baseline_payload)

            candidate = CONFIG["mobile_reflow_copy"]
            y0 = before[frame]["y"]

            async def apply_copy(specification):
                assert " ".join(specification[1]["text"].split()) == CONFIG["copy"][1]["text"]
                assert specification[2]["text"] == CONFIG["copy"][2]["text"]
                await call("update_shapes", {"updates": [
                    {"id": text_ids[1], "text": specification[1]["text"]},
                    {"id": text_ids[2], "y": y0 + specification[2]["y"]},
                ]})

            await apply_copy(candidate)
            prior_payload = await export(frame)
            assert digest(prior_payload) == CONFIG["published_reflow_export_sha256"]
            previous = await page.evaluate(STATE, tracked)
            prior_audit = audit_pngs(clean, prior_payload, candidate)
            prior_stress = check_viewport(clean, prior_payload, prior_audit)
            assert prior_stress["passing_positions"] == 50
            assert sum(prior_stress["sample_covered_ink"][252].values()) == 7256

            safe_copy = [dict(line) for line in candidate]
            safe_x = CONFIG["viewport_move_x"]
            frame_x = previous[frame]["x"]
            for line in safe_copy[1:]:
                line["x"] = safe_x

            async def move_x(x):
                await call("update_shapes", {"updates": [
                    {"id": text_ids[1], "x": frame_x + x, "y": y0 + candidate[1]["y"]},
                    {"id": text_ids[2], "x": frame_x + x, "y": y0 + candidate[2]["y"]},
                ]})

            await move_x(safe_x)
            safety_baseline = await export(frame)
            assert digest(safety_baseline) == CONFIG["viewport_safe_export_sha256"]
            safety_original = await page.evaluate(STATE, tracked)
            for key in text_ids[1:]:
                assert safety_original[key] == {**previous[key], "x": safe_x}
            safety_audit = audit_pngs(clean, safety_baseline, safe_copy)
            safe_stress = check_viewport(clean, safety_baseline, safety_audit)
            assert safe_stress["passing_positions"] == 253

            grid = [dict(line, **values) for line, values in zip(safe_copy, CONFIG["type_grid"], strict=True)]
            old_accent = CONFIG["accent_original_xyxy"]
            next_accent = CONFIG["accent_aligned_xyxy"]

            async def apply_grid(layout, accent_box):
                await call("update_shapes", {"updates": [
                    *[{"id": key, "x": frame_x + line["x"], "y": y0 + line["y"]}
                      for key, line in zip(text_ids, layout, strict=True)],
                    {"id": accent, "x": frame_x + accent_box[0], "y": y0 + accent_box[1]},
                ]})
                changed_sizes = [(key, line["size"]) for key, line in zip(text_ids, layout, strict=True)]
                # Exact non-preset sizes are applied through the same native editor
                # properties used by the text toolbar.
                await page.evaluate("""rows => {
                    const editor = window.__caEditor;
                    editor.run(() => {
                        for (const [id, size] of rows) {
                            const shape = editor.getShape(id);
                            if (shape.props.size !== size) editor.updateShape({id, type: 'ca-text', props: {size}});
                        }
                    });
                }""", changed_sizes)
                await page.evaluate("() => document.fonts.ready")

            await apply_grid(grid, next_accent)
            aligned = await export(frame)
            assert digest(aligned) == CONFIG["aligned_export_sha256"]
            aligned_scene = await page.evaluate(STATE, tracked)
            await call("update_shapes", {"updates": [{"id": key, "opacity": 0} for key in text_ids]})
            candidate_clean = await export(frame)
            await call("update_shapes", {"updates": [{"id": key, "opacity": 1} for key in text_ids]})
            assert await export(frame) == aligned
            baseline_audit = audit_pngs(candidate_clean, aligned, grid)
            baseline_stress = check_viewport(candidate_clean, aligned, baseline_audit)
            assert baseline_stress["passing_positions"] == 253
            role_id = text_ids[0]
            role_before = {key: aligned_scene[role_id][key] for key in ("font", "size")}
            role_after = CONFIG["role_proposal"]
            await call("focus", {"ids": [frame]})

            async def role_style_patch(style):
                # The exact values reuse the same generic editable text properties
                # the toolbar changes. The artboard and every other shape stay stable.
                await page.evaluate("""([id, props]) => {
                    const editor = window.__caEditor;
                    editor.updateShape({id, type: 'ca-text', props});
                }""", [role_id, style])
                await page.evaluate("() => document.fonts.ready")

            async def actual_platform_font():
                selector = await page.evaluate(
                    """id => `[data-shape-id="${CSS.escape(id)}"] .ca-text__box`""", role_id
                )
                text = page.locator(selector)
                await text.wait_for()
                computed = await text.evaluate("""e => {
                    const style = getComputedStyle(e);
                    const ctx = document.createElement('canvas').getContext('2d');
                    ctx.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
                    return {family: style.fontFamily, size: style.fontSize,
                            advance: ctx.measureText(e.textContent).width};
                }""")
                tool = await context.new_cdp_session(page)
                try:
                    await tool.send("DOM.enable")
                    await tool.send("CSS.enable")
                    dom = await tool.send("DOM.getDocument")
                    node = await tool.send("DOM.querySelector", {"nodeId": dom["root"]["nodeId"],
                                                                  "selector": selector})
                    fonts = await tool.send("CSS.getPlatformFontsForNode", {"nodeId": node["nodeId"]})
                finally:
                    await tool.detach()
                return {**computed, "platform_fonts": fonts["fonts"]}

            font_before = await actual_platform_font()
            await role_style_patch(role_after)
            font_after = await actual_platform_font()
            payload = await export(frame)
            await role_style_patch(role_before)
            assert await export(frame) == aligned
            await role_style_patch(role_after)
            assert await export(frame) == payload
            after = await page.evaluate(STATE, tracked)
            assert {k: v for k, v in after.items() if k != role_id} == {
                k: v for k, v in aligned_scene.items() if k != role_id
            }
            assert after[role_id] == {**aligned_scene[role_id], **role_after}

            design = [dict(line) for line in grid]
            design[0]["size"] = role_after["size"]
            candidate_audit = audit_pngs(candidate_clean, payload, design)
            candidate_stress = check_viewport(candidate_clean, payload, candidate_audit)
            crop_stats = crop_anchors(candidate_audit)
            boxes = dict(line_boxes(candidate_audit))
            role_text = design[0]["text"]
            ink_left = [box[0] for box in boxes.values()]
            left_span = [min(ink_left), max(ink_left)]
            clearance = candidate_stress["crop_width"] - boxes[role_text][2]
            projected = candidate_stress["resampled_display_ink"]
            is_condensed_font = bool(font_after["platform_fonts"]) and all(
                row["postScriptName"] == "DejaVuSansCondensed" for row in font_after["platform_fonts"]
            )
            checks = {
                "chromium_resolved_condensed_font": is_condensed_font,
                "native_role_line_320px_height_at_least_ten": min(sample[role_text]["height_px"] for sample in projected[320].values()) >= 10,
                "right_clearance_at_least_32_source_px": clearance >= 32,
                "all_253_crop_positions_protected": (
                    candidate_stress["passing_positions"] == 253
                    and crop_stats["anchor_positions_preserving_all_ink"] == 253
                ),
                "original_alignment_band_preserved": left_span == [752, 754],
                "role_ink_contrast_at_least_4_5": candidate_audit["glyphs"][0]["target_ink_vs_brightest_background_ratio"] >= 4.5,
            }
            orig_role = dict(line_boxes(baseline_audit))[role_text]
            diff_receipt = lines_only_difference(aligned, payload, [orig_role, boxes[role_text]])

            (OUT / "direction-c-viewport-role.png").write_bytes(payload)
            for w in (320, 390):
                comparison(aligned, payload, w, OUT / f"viewport-{w}-before-after.jpg")
            receipt.update(aligned_baseline_sha256=digest(aligned), previous_actual_ink=baseline_audit,
                           candidate_actual_ink=candidate_audit, previous_viewport_stress=baseline_stress,
                           candidate_viewport_stress=candidate_stress, candidate_crop_only=crop_stats,
                           rendered_chromium_font_before=font_before, rendered_chromium_font_after=font_after,
                           common_ink_left_x_range=left_span, role_right_clearance_source_px=clearance,
                           protected_area_diff=diff_receipt, all_other_shape_state_preserved=True,
                           candidate_checks=checks, candidate_targets_met=all(checks.values()),
                           two_layouts_restored_byte_for_byte=True)

            backend = urljoin(app_url, f"/api/comfyart/projects/{project}")
            for _ in range(100):
                response = await page.request.get(backend)
                assert response.ok
                stored = await response.json()
                records = stored["document"]["store"]
                if all(identity in records for identity in tracked) and all(
                    records[role_id]["props"][key] == val for key, val in role_after.items()
                ):
                    break
                await page.wait_for_timeout(150)
            else:
                raise AssertionError("Native reflow edits did not persist")
            (OUT / "project-snapshot.json").write_text(json.dumps(stored, indent=2, ensure_ascii=False)+"\n")
            await page.close()
            page = await context.new_page()
            await page.goto(f"{app_url}?project={project}", wait_until="domcontentloaded")
            await page.wait_for_function("ids=>ids.every(id=>window.__caEditor?.getShape(id))", arg=tracked, timeout=16000)
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            await _bind_open_project(page)
            assert after == await page.evaluate(STATE, tracked)
            original_again = await page.request.get(urljoin(app_url, original["asset"]["url"]))
            assert original_again.ok and await original_again.body() == paid_bytes
            await call("focus", {"ids": [frame]})
            await page.wait_for_function("""id=>{
                const im=document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`);
                return im?.complete&&im.naturalWidth>0;
            }""", arg=tile, timeout=14000)
            await page.screenshot(path=OUT / "reopened-direction-c-artboard.jpg", type="jpeg", quality=90)
            await page.locator(".ca-top").get_by_role("button", name="Export", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="Export options")
            await dialog.get_by_role("button", name="1x", exact=True).click()
            async with page.expect_download() as download:
                await dialog.get_by_role("button", name="Export", exact=True).click()
            assert (await (await download.value).path()).read_bytes() == payload
            assert not mock_ws["quotes"] and not mock_ws["submits"] and not blocked
            receipt.update(verified=True, preview_sha256=digest(payload), physical_pixels=[WIDTH, HEIGHT],
                           editable_copy_count=len(text_ids), edited_and_restored=True,
                           reopened_ui_1x_matches=True, supplier_quotes=0, supplier_submissions=0,
                           paid_source_matches_after_reopen=True, canvas_asset_alias_matches=True)
        finally:
            receipt.update(mcp_calls=calls, blocked_generation_attempts=blocked)
            (OUT / "receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False)+"\n")
            if not receipt["verified"]:
                await page.screenshot(path=OUT / "diagnostic.jpg", type="jpeg", timeout=5000)
            await browser.close()
