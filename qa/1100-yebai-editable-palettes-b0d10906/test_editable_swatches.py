"""Local editable B/C composition through the actual ComfyArt browser relay."""

from base64 import b64decode
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageChops
from playwright.async_api import async_playwright, expect

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


FIXTURE = Path(__file__).parent


def color_at(image, point):
    x, y = point
    samples = [image.getpixel((a, b)) for a in range(x - 2, x + 3) for b in range(y - 2, y + 3)]
    return "#" + "".join(f"{round(median(sample[i] for sample in samples)):02X}" for i in range(3))


def lightness(color):
    rgb = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    vals = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
    return sum(v * weight for v, weight in zip(vals, (0.2126, 0.7152, 0.0722), strict=True))


async def test_editable_yebai_swatches(app_url, mock_ws, ws_forward):
    pin = json.loads((FIXTURE / "pin.json").read_text())
    actual = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert actual == [pin[k] for k in ("head", "tree", "dist")]
    layout = json.loads((FIXTURE / "layout.json").read_text())
    width, height = layout["pixels"]
    assert width * 9 == height * 16
    region = layout["footer"]
    source_dir = Path(os.environ["YEBAI_SWATCH_SOURCE"])
    out = Path(os.environ["YEBAI_SWATCH_OUT"])
    model_commands = []
    write_settings(**{"enable-mcp": True})

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script('''localStorage.setItem("comfyart.lang", "zh");
            localStorage.setItem("comfyart.e2e", "1"); localStorage.setItem("comfyart.theme", "light");''')
        await page.goto(app_url + "?project=yebai-swatches&new=1")
        await page.wait_for_function("() => Boolean(window.__caEditor)")
        project, _ = await _bind_open_project(page)

        async def call(name, arguments):
            model_commands.append(name)
            return await mcp_commands.submit_command(name, arguments, project)

        async def images():
            return {i["id"]: i for i in (await call("get_canvas", {}))["shapes"] if i["type"] == "image"}

        async def image_bytes(item):
            url = urljoin(app_url, item["url"])
            assert urlsplit(url).netloc == urlsplit(app_url).netloc
            response = await page.request.get(url, max_redirects=0)
            assert response.ok
            return await response.body()

        async def export(frame):
            encoded = await page.evaluate("""async id => {
                const result = await window.__caEditor.toImage([id], {
                    format:'png', scale:1, pixelRatio:1, background:false, padding:0,
                });
                return new Promise((resolve, reject) => {
                    const reader = new FileReader();
                    reader.onload = () => resolve(reader.result.split(',')[1]);
                    reader.onerror = reject;
                    reader.readAsDataURL(result.blob);
                });
            }""", frame)
            raw = b64decode(encoded)
            with Image.open(BytesIO(raw)) as exported:
                assert exported.size == (width, height) and exported.format == "PNG"
                return raw, exported.convert("RGB")

        async def wait_saved(ids, extra=()):
            for _ in range(60):
                response = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
                assert response.ok
                serialized = json.dumps(await response.json(), ensure_ascii=False)
                if all(value in serialized for value in [*ids, *extra]):
                    return
                await page.wait_for_timeout(100)
            raise AssertionError("The project save did not contain the expected editable objects")

        async def reopen():
            ws_forward.clear()
            mcp_commands._pages.clear()
            await page.goto(app_url + f"?project={project}")
            await page.wait_for_function("() => Boolean(window.__caEditor)")
            await _bind_open_project(page)

        records, board_ids, baselines = {}, {}, {}
        used_images = set()
        all_ids = []
        for index, spec in enumerate(layout["boards"]):
            direction = spec["direction"]
            original_path = source_dir / spec["file"]
            original_raw = original_path.read_bytes()
            assert sha256(original_raw).hexdigest() == spec["sha256"]
            with Image.open(BytesIO(original_raw)) as ref:
                assert ref.format == "PNG" and ref.size == (width, height)
                rgb = ref.convert("RGB")
            assert all(color_at(rgb, s["sample"]) == s["hex"] for s in spec["swatches"])
            colors = sorted((lightness(spec["text_color"]), lightness(color_at(rgb, spec["footer_sample"]))))
            contrast = (colors[1] + .05) / (colors[0] + .05)
            assert contrast >= 4.5

            await page.locator("input[type=file][accept*=image]").first.set_input_files(original_path)
            await page.wait_for_function("n => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').length === n",
                                         arg=index + 1)
            current = await images()
            [original_id] = set(current) - used_images
            used_images.add(original_id)
            assert sha256(await image_bytes(current[original_id])).hexdigest() == spec["sha256"]
            x = index * 2820
            frame = (await call("create_frame", {"name": f"{direction} · {spec['label']}", "x": x, "y": 0,
                                                 "width": width, "height": height}))["id"]
            updated = await call("update_shapes", {"updates": [{"id": original_id, "frame": frame, "x": x, "y": 0,
                                                                  "width": width, "height": height}]})
            assert updated["updated"] == [original_id]
            _, baselines[direction] = await export(frame)
            assert ImageChops.difference(rgb, baselines[direction]).getbbox() is None

            async def label(content, x, y, width, size=32):
                return (await call("add_text", {"frame": frame, "text": content, "x": x, "y": y, "width": width,
                                                "font_size": size, "font": "Noto Sans CJK SC", "color": spec["text_color"]}))["id"]

            title = await label("色板", 368, 1372, 116, 34)
            shapes, labels = [], []
            for swatch_index, swatch in enumerate(spec["swatches"]):
                left = 530 + swatch_index * 353
                shapes.append((await call("add_shape", {"frame": frame, "kind": "rect", "x": left, "y": 1377,
                                                         "width": 40, "height": 33, "fill": swatch["hex"],
                                                         "stroke": spec["stroke"]}))["id"])
                labels.append(await label(f"{swatch['name']}  {swatch['hex']}", left + 53, 1373, 286))
            ids = [frame, original_id, title, *shapes, *labels]
            all_ids.extend(ids)
            board_ids[direction] = (frame, original_id, title, shapes, labels)
            records[direction] = {"original_file": spec["file"], "source_sha256": spec["sha256"],
                                  "frame_pixels": [width, height], "editable_swatches": len(shapes),
                                  "editable_labels": len(labels) + 1, "samples": spec["swatches"],
                                  "footer_text_contrast": round(contrast, 2)}

        await wait_saved(all_ids)
        await reopen()
        altered = {"B": "色板 B", "C": "色板 C"}
        headings = [board_ids[d][2] for d in altered]
        revised = await call("update_shapes", {"updates": [{"id": i, "text": s} for i, s in zip(headings, altered.values(), strict=True)]})
        assert revised["updated"] == headings
        await wait_saved(all_ids, altered.values())
        await reopen()
        assert await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id).props.text)", headings) == list(altered.values())
        assert (await call("update_shapes", {"updates": [{"id": i, "text": "色板"} for i in headings]}))["updated"] == headings
        await wait_saved(all_ids, ['"text": "色板"'])
        await reopen()
        assert await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id).props.text)", headings) == ["色板", "色板"]

        # Verify editable vector/text objects and compare the browser export with the unmodified source pixels.
        reopened = await images()
        for spec in layout["boards"]:
            direction = spec["direction"]
            frame, original_id, title, shapes, labels = board_ids[direction]
            assert sha256(await image_bytes(reopened[original_id])).hexdigest() == spec["sha256"]
            children = await page.evaluate("""([frame, ids]) => {
                const editor = window.__caEditor;
                const f = editor.getShape(frame);
                return ids.map(id => { const shape = editor.getShape(id); const b = editor.getShapePageBounds(shape);
                    return {type: shape.type, parent: shape.parentId, fill: shape.props.fill, text: shape.props.text,
                            x: b.x-f.x, y: b.y-f.y, w: b.w, h: b.h}; });
            }""", [frame, [original_id, title, *shapes, *labels]])
            [background, heading, *details] = children
            assert [background[key] for key in ("type", "parent", "x", "y", "w", "h")] == ["image", frame, 0, 0, width, height]
            assert heading["type"] == "ca-text" and heading["text"] == "色板"
            assert all(c["parent"] == frame and c["x"] >= region["left"] and c["x"] + c["w"] <= region["right"]
                       and c["y"] >= region["top"] and c["y"] + c["h"] <= region["bottom"] for c in [heading, *details])
            assert [c["fill"] for c in details[:5]] == [s["hex"] for s in spec["swatches"]]
            assert [c["text"] for c in details[5:]] == [f"{s['name']}  {s['hex']}" for s in spec["swatches"]]
            raw, image = await export(frame)
            changes = ImageChops.difference(baselines[direction], image).getbbox()
            assert changes is not None
            assert (changes[0] >= region["left"] and changes[1] >= region["top"]
                    and changes[2] <= region["right"] and changes[3] <= region["bottom"]), changes
            (out / f"board-{direction.lower()}-editable.png").write_bytes(raw)
            await page.evaluate("""id => { const e = window.__caEditor; e.selectNone();
                e.zoomToBounds(e.getShapePageBounds(id), {inset: 55, animation: {duration: 0}}); }""", frame)
            await expect(page.get_by_text(str(spec["swatches"][0]["name"]) + "  " + spec["swatches"][0]["hex"], exact=True)).to_be_visible()
            await page.screenshot(path=out / f"board-{direction.lower()}-canvas.jpg", quality=90, animations="disabled")
            records[direction].update(reopened_canvas_sha256=spec["sha256"], exported_png_sha256=sha256(raw).hexdigest(),
                                      localized_pixel_diff=list(changes), preserved_original_pixels_outside_footer=True,
                                      restored_editable_objects=[{key: value for key, value in obj.items() if key != "parent"}
                                                                 for obj in [heading, *details]])

        assert not mock_ws["quotes"] and not mock_ws["submits"]
        receipt = {"pin": pin, "scope": "derived native editable canvas prototype", "changes": records,
                   "saved_and_reopened_heading_edits": altered, "reopens": 3, "commands": sorted(set(model_commands)),
                   "supplier_quotes": 0, "supplier_submits": 0, "new_provider_spend_usd": 0,
                   "direction_picker_changed": False, "platform_followup_approved": False}
        (out / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
