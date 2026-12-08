"""Reopen compact palette companions beside archived paid B/C boards."""
from base64 import b64encode
from collections import Counter
from hashlib import sha256
from io import BytesIO
from math import ceil
import subprocess
import json
import os
import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageColor
from playwright.async_api import async_playwright

from ComfyArt.api import mcp_commands
from test_a_class_fullapp_e2e_911 import _bind_open_project, ws_forward  # noqa: F401
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
import test_complete_palette as previous


CARD_WIDTH, CARD_HEIGHT = 640, 632
TYPE_SIZE = 36
FIRST_ROW, ROW_STEP = 126, 94
THEMES = {
    "B": {"surface": "#0F2232", "foreground": "#D3B690", "edge": "#A99373"},
    "C": {"surface": "#F0E9DF", "foreground": "#284266", "edge": "#6C777C"},
}


def luminance(color):
    values = [value / 255 for value in ImageColor.getrgb(color)]
    channels = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055)**2.4
                for value in values]
    return sum(channel * weight for channel, weight in zip(channels, (0.2126, 0.7152, 0.0722), strict=True))


def contrast(foreground, background):
    dark, light = sorted((luminance(foreground), luminance(background)))
    return round((light + 0.05) / (dark + 0.05), 2)


async def add_companion(project, role, label, chips, board):
    async def submit(action, payload):
        result = await mcp_commands.submit_command(action, payload, project)
        assert result["id"].startswith("shape:"), result
        return result["id"]

    name = f"{role} · {label} 色板"
    frame = await submit("create_frame", {"name": name, "x": board["x"],
        "y": board["y"] + board["height"] + 44, "width": CARD_WIDTH, "height": CARD_HEIGHT})
    theme = THEMES[role]

    async def add_text(value, x, y, width, size=TYPE_SIZE):
        return await submit("add_text", {"frame": frame, "text": value, "x": x, "y": y,
            "width": width, "font_size": size, "font": "Noto Sans CJK SC", "color": theme["foreground"]})

    async def add_rect(x, y, width, height, fill, stroke):
        return await submit("add_shape", {"frame": frame, "kind": "rect", "x": x, "y": y,
            "width": width, "height": height, "fill": fill, "stroke": stroke})

    await add_rect(0, 0, CARD_WIDTH, CARD_HEIGHT, theme["surface"], theme["surface"])
    title = await add_text(name, 34, 34, 540, 42)
    for i, chip in enumerate(chips):
        top = FIRST_ROW + ROW_STEP * i
        await add_rect(36, top, 52, 52, chip["hex"], theme["edge"])
        await add_text(chip["name"], 120, top + 2, 196)
        await add_text(chip["hex"], 346, top + 2, 238)
    return frame, title, name


async def wait_saved(page, app_url, project, ids, expected=None):
    for _ in range(100):
        response = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
        assert response.ok
        saved = (await response.json()).get("document", {}).get("store", {})
        if all(identifier in saved for identifier in ids) and all(
            saved.get(identifier, {}).get("props", {}).get("text") == value
            for identifier, value in (expected or {}).items()
        ):
            return
        await page.wait_for_timeout(100)
    raise AssertionError("mobile palette frame or edits did not autosave")


async def phone_view(context, role, width, board, companion, output):
    mobile = await context.new_page()
    try:
        await mobile.set_viewport_size({"width": width, "height": 724})
        old, new = [b64encode(raw).decode("ascii") for raw in (board, companion)]
        await mobile.set_content(f"""<!doctype html>
        <html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
        <style>
          body {{ background:#E8E4DA; margin:0; padding:12px;
                 font:600 13px/1.35 'Noto Sans CJK SC', sans-serif; color:#273132 }}
          figure {{ margin:0 0 16px }}
          figure:last-child {{ margin-bottom:0 }}
          figcaption {{ margin:0 0 7px }}
          img {{ display:block; width:100%; height:auto }}
        </style>
        <main>
          <figure><figcaption>整板缩览</figcaption>
            <img id="board" alt="方向板" src="data:image/png;base64,{old}"></figure>
          <figure><figcaption>独立色板</figcaption>
            <img id="palette" alt="对应方向的可编辑色板" src="data:image/png;base64,{new}"></figure>
        </main></html>""", wait_until="load")
        await mobile.evaluate("document.fonts.ready")
        dimensions = await mobile.evaluate("""() => {
            const measure = id => {
              const img = document.getElementById(id);
              const bounds = img.getBoundingClientRect();
              return {width:bounds.width,height:bounds.height,x:bounds.x,y:bounds.y,
                      original:[img.naturalWidth,img.naturalHeight]};
            };
            return {viewport:innerWidth, scroll:document.documentElement.scrollWidth,
                    board:measure('board'), palette:measure('palette')};
        }""")
        assert dimensions["viewport"] == dimensions["scroll"] == width
        old_layout, new_layout = dimensions["board"], dimensions["palette"]
        assert old_layout["original"] == [2560, 1440]
        assert new_layout["original"] == [CARD_WIDTH, CARD_HEIGHT]
        assert old_layout["width"] == new_layout["width"] == width - 24
        previous_px = 32 * old_layout["width"] / 2560
        companion_px = TYPE_SIZE * new_layout["width"] / CARD_WIDTH
        assert companion_px >= 16 and companion_px / previous_px >= 4
        phone_visible_height = ceil(new_layout["y"] + new_layout["height"] + 12)
        full = await mobile.screenshot(clip={"x": 0, "y": 0, "width": width, "height": phone_visible_height})
        with Image.open(BytesIO(full)) as screen:
            assert screen.width == width
            color = ImageColor.getrgb(THEMES[role]["foreground"])
            scale = new_layout["width"] / CARD_WIDTH
            ink_rows = []
            for slot in range(5):
                line_top = FIRST_ROW + ROW_STEP * slot
                evidence = {}
                for column, start, end in (("name", 119, 318), ("hex", 345, 586)):
                    box = [int(new_layout["x"] + start * scale),
                           int(new_layout["y"] + line_top * scale),
                           int(new_layout["x"] + end * scale),
                           int(new_layout["y"] + (line_top + 53) * scale)]
                    sample = screen.convert("RGB").crop(box)
                    active = [(x, y) for y in range(sample.height) for x in range(sample.width)
                              if max(abs(actual - target) for actual, target in
                                     zip(sample.getpixel((x, y)), color, strict=True)) <= 35]
                    assert active
                    height = max(y for _, y in active) - min(y for _, y in active) + 1
                    assert height >= 9
                    assert min(x for x, _ in active) > 0 and max(x for x, _ in active) < sample.width - 2
                    assert min(y for _, y in active) > 0 and max(y for _, y in active) < sample.height - 2
                    evidence[column] = height
                ink_rows.append(evidence)
            screen.convert("RGB").save(output / f"direction-{role.lower()}-{width}px.jpg",
                                       quality=91, optimize=True, subsampling=0)
        return {"viewport_css_px": width, "render_width_css_px": new_layout["width"],
                "board_footer_css_px": round(previous_px, 2), "companion_text_css_px": round(companion_px, 2),
                "no_horizontal_overflow": True, "observed_ink_height_css_px": ink_rows}
    finally:
        await mobile.close()


async def test_yebai_mobile_companions(app_url, mock_ws, ws_forward):
    import folder_paths

    out = Path(os.environ["YEBAI_ARTIFACTS"])
    data = json.loads(Path(os.environ["YEBAI_SWATCH_LAYOUT"]).read_text())
    verified = Path(os.environ["YEBAI_EDITABLE_SEED"])
    original_dir = Path(os.environ["YEBAI_PAID_ORIGINALS"])
    project = "yebai-mobile-palette-gate"
    specs = {row["direction"]: row for row in data["boards"]}
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert tuple(pins) == previous.CANDIDATE
    seed = (verified / "reopened-editable-project.json").read_bytes()
    original_receipt = (verified / "receipt.json").read_bytes()
    assert sha256(seed).hexdigest() == "c8c4ff10960a3e1abf99aa1ffe83fb8d222b4bc1f78525598a5e0a871b40b71b"
    assert sha256(original_receipt).hexdigest() == "b5479384fd4e28ef90eb512c02c23644df693626932870099c9e757138cb8021"
    previous_receipt = json.loads(original_receipt)
    assert previous_receipt["pin"] == pins
    assert not previous_receipt["direction_options"]["selected"]
    assert previous_receipt["direction_options"]["submit_disabled"]
    assert previous_receipt["stage_two_quotes"] == 0
    wave_output = Path(folder_paths.STATE["base"]) / "output" / "wavespeed"
    wave_output.mkdir(exist_ok=True)
    for index, spec in enumerate(specs.values(), start=1):
        source = original_dir / spec["file"]
        assert sha256(source.read_bytes()).hexdigest() == spec["sha256"]
        (wave_output / f"ws_task{index}_0.png").symlink_to(source)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(locale="zh-CN", viewport={"width": 1440, "height": 900})
        await context.add_init_script("localStorage.setItem('comfyart.e2e','1')")
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        created = await context.request.put(urljoin(app_url, f"/api/comfyart/projects/{project}"),
                                            data={"name": "野白伴随色板回放", "snapshot": json.loads(seed)})
        assert created.ok
        prohibited = []
        context.on("request", lambda req: prohibited.append(req.url) if any(
            part in urlsplit(req.url).path for part in ("/wavespeed/run", "/wavespeed/upload", "/upload/image", "/bot/confirm", "/bot/answer")
        ) else None)
        project_url = urljoin(app_url, f"?project={project}")
        page = await context.new_page()
        await page.goto(project_url)
        ids = {role: previous_receipt["boards"][role]["frame_id"] for role in "BC"}
        await page.wait_for_function("ids => !!window.__caEditor && ids.every(id => window.__caEditor.getShape(id))",
                                     arg=list(ids.values()), timeout=12000)
        assert (await _bind_open_project(page))[0] == project
        boards = await page.evaluate("""ids => {
            const e = window.__caEditor;
            return Object.fromEntries(Object.entries(ids).map(([role, id]) => {
                const bounds = e.getShapePageBounds(id);
                return [role, {id,x:bounds.x,y:bounds.y,height:bounds.h}];
            }));
        }""", ids)
        before = {role: await previous.capture(page, board["id"]) for role, board in boards.items()}
        companions = {}
        snapshots = {}
        for role in "BC":
            spec = specs[role]
            assert sha256(before[role][0]).hexdigest() == previous_receipt["boards"][role]["after_reopen_png_sha256"]
            frame, title, name = await add_companion(project, role, spec["label"], spec["swatches"], boards[role])
            companions[role] = frame
            temporary = f"{role} 可编辑色板"
            for value in (temporary, name):
                result = await mcp_commands.submit_command(
                    "update_shapes", {"updates": [{"id": title, "text": value}]}, project)
                assert result["updated"] == [title]
                await wait_saved(page, app_url, project, [frame, title], {title: value})
            raw, objects = snapshots[role] = await previous.capture(page, frame)
            assert Counter(row["type"] for row in objects) == {"ca-shape": 6, "ca-text": 11}
            expected_text = [name, *(value for chip in spec["swatches"] for value in (chip["name"], chip["hex"]))]
            assert [row["text"] for row in objects if row["type"] == "ca-text"] == expected_text
            assert [row["fill"] for row in objects if row["type"] == "ca-shape"] == [
                THEMES[role]["surface"], *(chip["hex"] for chip in spec["swatches"])]
            assert contrast(THEMES[role]["foreground"], THEMES[role]["surface"]) >= 4.5
            with Image.open(BytesIO(raw)) as image:
                assert image.size == (CARD_WIDTH, CARD_HEIGHT)
                rgb = image.convert("RGB")
                colors = [previous.colored_sample(rgb, 62, FIRST_ROW + ROW_STEP * i + 24) for i in range(5)]
                assert colors == [chip["hex"] for chip in spec["swatches"]]
        await wait_saved(page, app_url, project, list(companions.values()) +
                         [obj["id"] for _, objects in snapshots.values() for obj in objects])
        await page.close()

        restored = await context.new_page()
        await restored.goto(project_url)
        await restored.wait_for_function("ids => !!window.__caEditor && ids.every(id => window.__caEditor.getShape(id))",
                                         arg=list(ids.values()) + list(companions.values()), timeout=12000)
        records = {}
        for role, frame in companions.items():
            reopened_raw, reopened_objects = await previous.capture(restored, frame)
            assert (reopened_raw, reopened_objects) == snapshots[role]
            assert await previous.capture(restored, boards[role]["id"]) == before[role]
            source = next(row for row in before[role][1] if row["type"] == "image")
            source_image = urljoin(app_url, source["src"])
            assert urlsplit(source_image).netloc == urlsplit(app_url).netloc
            response = await restored.request.get(source_image, max_redirects=0)
            assert response.ok and sha256(await response.body()).hexdigest() == specs[role]["sha256"]
            (out / f"direction-{role.lower()}-companion.png").write_bytes(reopened_raw)
            records[role] = {
                "original_paid_sha256": specs[role]["sha256"],
                "existing_board_before_and_reopened_sha256": sha256(before[role][0]).hexdigest(),
                "native_export_before_and_reopened_sha256": sha256(reopened_raw).hexdigest(),
                "native_export_pixels": [CARD_WIDTH, CARD_HEIGHT],
                "editable_objects": reopened_objects, "title_edit_and_restore": True,
                "text_contrast_ratio": contrast(THEMES[role]["foreground"], THEMES[role]["surface"]),
                "mobile": [await phone_view(context, role, width, before[role][0], reopened_raw, out)
                           for width in (390, 320)],
            }
        assert not prohibited and not mock_ws["submits"] and not mock_ws["quotes"]
        await browser.close()
    receipt = {"pin": pins, "source_project_sha256": sha256(seed).hexdigest(),
               "source_receipt_sha256": sha256(original_receipt).hexdigest(),
               "prior_direction_options": previous_receipt["direction_options"],
               "new_stage_two_quotes": 0, "external_provider_requests": 0, "new_cost_usd": 0, "boards": records}
    (out / "mobile-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
