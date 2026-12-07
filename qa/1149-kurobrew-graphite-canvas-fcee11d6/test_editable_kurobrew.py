"""Local-only native canvas proof for the graphite KuroBrew page concept."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright, expect

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


FIXTURE = Path(__file__).parent


def luminance(color):
    rgb = [int(color[pos:pos + 2], 16) / 255 for pos in (1, 3, 5)]
    linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
    return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))


async def test_editable_kurobrew(app_url, mock_ws, ws_forward):
    pin = json.loads((FIXTURE / "pin.json").read_text())
    actual = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True)
    assert actual.splitlines() == [pin[key] for key in ("head", "tree", "dist")]
    layout = json.loads((FIXTURE / "layout.json").read_text())
    palette = layout["colors"]
    backdrop = luminance(palette["graphite"])
    tones = sorted({item["tone"] for item in layout["text"]})
    contrast = {tone: (luminance(palette[tone]) + 0.05) / (backdrop + 0.05) for tone in tones}
    assert min(contrast.values()) >= 4.5
    originals = Path(os.environ["KURO_QA_ASSETS"])
    output = Path(os.environ["KURO_QA_OUT"])
    editor_shapes = "ids => ids.map(id => window.__caEditor.getShape(id))"
    write_settings(**{"enable-mcp": True})

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1440, "height": 1100}, locale="en-US")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("""
            localStorage.setItem("comfyart.lang", "en");
            localStorage.setItem("comfyart.e2e", "1");
        """)
        await page.add_init_script(f'localStorage.setItem("comfyart.theme", {json.dumps(layout["app_theme"])});')
        await page.goto(app_url + f"?project={layout['project']}&new=1")
        await page.wait_for_function("() => !!window.__caEditor")
        project, _ = await _bind_open_project(page)
        operations = []

        async def call(name, args):
            operations.append(name)
            return await mcp_commands.submit_command(name, args, project)

        async def canvas_images():
            return {item["id"]: item for item in (await call("get_canvas", {}))["shapes"] if item["type"] == "image"}

        async def measure(item):
            view_url = urljoin(app_url, item["url"])
            assert urlsplit(view_url).netloc == urlsplit(app_url).netloc
            response = await page.request.get(view_url, max_redirects=0)
            assert response.ok
            raw = await response.body()
            with Image.open(BytesIO(raw)) as image:
                assert image.format == "PNG"
                pixels = list(image.size)
            return sha256(raw).hexdigest(), pixels

        boxes, images = [], []
        seen = set()
        for index, spec in enumerate(layout["images"], start=1):
            source = originals / spec["file"]
            assert sha256(source.read_bytes()).hexdigest() == spec["sha256"]
            await page.locator("input[type=file][accept*=image]").first.set_input_files(source)
            await page.wait_for_function(
                "n => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').length === n",
                arg=index,
            )
            current = await canvas_images()
            [identifier] = set(current) - seen
            seen.add(identifier)
            assert await measure(current[identifier]) == (spec["sha256"], spec["pixels"])
            width = spec["width"]
            height = round(width * spec["pixels"][1] / spec["pixels"][0])
            boxes.append({"id": identifier, "x": spec["x"], "y": spec["y"], "width": width, "height": height})
            images.append({"name": spec["name"], "file": spec["file"], "source_sha256": spec["sha256"],
                           "canvas_sha256": spec["sha256"], "pixels": spec["pixels"], "id": identifier})

        width, height = layout["frame"]
        frame = (await call("create_frame", {"name": layout["frame_name"], "x": 0, "y": 0,
                                             "width": width, "height": height}))["id"]
        async def rect(x, y, width, height, tone):
            return (await call("add_shape", {"frame": frame, "kind": "rect", "x": x, "y": y,
                                             "width": width, "height": height, "fill": palette[tone]}))["id"]

        panels = [await rect(0, 0, width, height, "graphite")]
        panels.extend([await rect(**line) for line in layout["lines"]])
        outline = layout["photo_outline_px"]
        for box in boxes:
            panels.append(await rect(box["x"] - outline, box["y"] - outline,
                                     box["width"] + 2 * outline, box["height"] + 2 * outline, "steel_edge"))
        result = await call("update_shapes", {"updates": [{**box, "frame": frame} for box in boxes]})
        assert result["updated"] == [box["id"] for box in boxes]
        captions = {}
        for item in layout["text"]:
            result = await call("add_text", {"frame": frame, "text": item["text"],
                                             "x": item["x"], "y": item["y"], "width": item["width"],
                                             "font_size": item["size"], "font": item.get("font", layout["default_font"]),
                                             "align": item.get("align", "left"), "color": palette[item["tone"]]})
            captions[item["key"]] = result["id"]

        image_shapes = await page.evaluate(editor_shapes, [box["id"] for box in boxes])
        for shape, box in zip(image_shapes, boxes, strict=True):
            assert shape["parentId"] == frame
            assert (shape["x"], shape["y"], shape["props"]["w"], shape["props"]["h"]) == (
                box["x"], box["y"], box["width"], box["height"])
        ids = [frame, *seen, *captions.values(), *panels]
        before = await page.evaluate(editor_shapes, list(captions.values()))
        assert [shape["props"]["text"] for shape in before] == [item["text"] for item in layout["text"]]
        assert all(shape["parentId"] == frame and shape["type"] == "ca-text" for shape in before)

        async def wait_save(required):
            for _ in range(50):
                response = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
                assert response.ok
                serialized = json.dumps(await response.json(), ensure_ascii=False)
                if all(item in serialized for item in required):
                    return
                await page.wait_for_timeout(100)
            raise AssertionError("The normal project save did not contain the editable artboard")

        async def reopen():
            ws_forward.clear()
            mcp_commands._pages.clear()
            await page.goto(app_url + f"?project={project}")
            await page.wait_for_function("() => !!window.__caEditor")
            await _bind_open_project(page)

        await wait_save(ids)
        await reopen()
        copy = {"products_zh": "温控壶与磨豆机", "products_en": "Kettle and grinder"}
        changed = await call("update_shapes", {"updates": [
            {"id": captions[key], "text": value} for key, value in copy.items()
        ]})
        assert changed["updated"] == [captions[key] for key in copy]
        await wait_save([*ids, *copy.values()])
        await reopen()
        revised = await page.evaluate(editor_shapes, [captions[key] for key in copy])
        assert [shape["props"]["text"] for shape in revised] == list(copy.values())
        restored = await page.evaluate(editor_shapes, list(captions.values()))
        assert [shape["props"]["color"] for shape in restored] == [palette[item["tone"]] for item in layout["text"]]
        [ground] = await page.evaluate(editor_shapes, panels[:1])
        assert ground["props"]["fill"] == palette["graphite"]
        reopened = await canvas_images()
        assert set(reopened) == seen
        for record in images:
            digest, pixels = await measure(reopened[record.pop("id")])
            assert digest == record["source_sha256"] and pixels == record["pixels"]
            record["reopened_canvas_sha256"] = digest

        await call("focus", {"ids": [frame]})
        await page.evaluate("() => { window.__caEditor.selectNone(); }")
        await page.wait_for_timeout(350)
        await page.screenshot(path=output / "01-long-scroll.jpg", quality=88, animations="disabled")
        await page.evaluate("""
          () => { window.__caEditor.zoomToBounds({x: 0, y: 0, w: 1120, h: 800},
              {inset: 88, animation: {duration: 0}}); }
        """)
        await expect(page.get_by_text("温控壶与磨豆机", exact=True)).to_be_visible()
        await expect(page.get_by_text("Kettle and grinder", exact=True)).to_be_visible()
        await page.wait_for_timeout(350)
        await page.screenshot(path=output / "02-editable-hero.jpg", quality=88, animations="disabled")
        assert not mock_ws["submits"] and not mock_ws["quotes"]

        receipt = {"pin": pin, "scope": "editable bilingual graphite canvas layout prototype", "frame": layout["frame"],
                   "images": images, "editable_text_shapes": len(captions), "project_reopens": 2,
                   "saved_and_reopened_bilingual_edits": copy, "native_commands": sorted(set(operations)),
                   "palette": palette, "text_contrast_against_graphite": {tone: round(v, 2) for tone, v in contrast.items()},
                   "supplier_quotes": 0, "supplier_submits": 0, "new_provider_spend_usd": 0}
        (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
