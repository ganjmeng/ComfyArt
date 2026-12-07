"""Prove the archived original can use the existing editable canvas tools."""
import hashlib
import json
import os
import re
from pathlib import Path
from statistics import median
from urllib.parse import urljoin

from PIL import Image, ImageChops
from playwright.async_api import async_playwright, expect

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


def edges(start, end, count):
    return [round(start + index * (end - start) / count) for index in range(count + 1)]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pixels_pass(baseline, delivered, spec, columns, rows, lit):
    with Image.open(baseline) as base_png, Image.open(delivered) as final_png:
        assert base_png.size == final_png.size == tuple(spec["canvas"])
        base, final = base_png.convert("RGB"), final_png.convert("RGB")
        left, top, right, bottom = spec["cover"]
        changed = ImageChops.difference(base, final).getbbox()
        assert changed is not None
        assert left - 2 <= changed[0] and top - 2 <= changed[1]
        assert changed[2] <= right + 2 and changed[3] <= bottom + 2
        sample_start = rows[0] + 12
        sample_stop = rows[1] - 12
        rail_pixels = []
        for x in range(columns[0] - 3, columns[-1] + 4):
            colors = [final.getpixel((x, y)) for y in range(sample_start, sample_stop)]
            if median(c[1] for c in colors) >= 65 and median(c[1] - c[0] for c in colors) >= 35:
                rail_pixels.append(x)
        peaks = []
        for x in rail_pixels:
            if not peaks or x != peaks[-1][-1] + 1:
                peaks.append([])
            peaks[-1].append(x)
        assert len(peaks) == len(columns), (len(peaks), peaks)
        assert all(abs(median(peak) - edge) <= 2 for peak, edge in zip(peaks, columns))
        for row, (y0, y1) in enumerate(zip(rows, rows[1:]), start=1):
            for col, (x0, x1) in enumerate(zip(columns, columns[1:]), start=1):
                x, y = (x0 + x1) // 2, (y0 + y1) // 2
                green = median(final.getpixel((u, v))[1]
                               for u in range(x - 2, x + 3) for v in range(y - 2, y + 3))
                assert (green >= 180) == ((row, col) in lit)
        return {"pixel_rail_centers": [median(peak) for peak in peaks], "changed_bbox": list(changed)}


async def native_export(page, frame, destination, call, screenshot=None):
    await call("focus", {"ids": [frame]})
    toolbar = page.locator(".ca-toolbar--frame")
    await toolbar.get_by_title("Export Artboard", exact=True).click()
    await page.get_by_role("button", name="1x", exact=True).click()
    if screenshot:
        await page.screenshot(path=screenshot, animations="disabled")
    async with page.expect_download() as download:
        await page.locator(".ca-panel__foot .ca-panel__primary").click()
    await (await download.value).save_as(destination)


async def test_editable_grid(app_url, mock_ws, ws_forward):
    source = Path(os.environ["GRID_BASE"])
    output = Path(os.environ["GRID_OUT"])
    spec = json.loads(Path(os.environ["GRID_SPEC"]).read_text())
    assert digest(source) == spec["source_sha256"]
    with Image.open(source) as img:
        assert img.size == tuple(spec["canvas"])

    width, height = spec["canvas"]
    cover_x, cover_y, cover_right, cover_bottom = spec["cover"]
    grid_x, grid_y, grid_right, grid_bottom = spec["grid"]
    columns = edges(grid_x, grid_right, spec["columns"])
    rows = edges(grid_y, grid_bottom, len(spec["rows"]))
    colors = spec["colors"]
    half_rail = spec["rail_width"] / 2
    definitions = {}

    write_settings(**{"enable-mcp": True})
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US")
        await context.route(re.compile(r"^https?://(?!127.0.0.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script(
            "localStorage.setItem('comfyart.lang','en'); localStorage.setItem('comfyart.e2e','1')"
        )
        await page.goto(app_url + "?project=crt-editable-grid&new=1")
        await page.wait_for_function("() => !!window.__caEditor")
        project, _ = await _bind_open_project(page)

        async def call(name, args):
            return await mcp_commands.submit_command(name, args, project)

        await page.locator("input[type=file][accept*=image]").first.set_input_files(source)
        await page.locator(".tl-image").first.wait_for()
        [image] = [shape for shape in (await call("get_canvas", {}))["shapes"] if shape["type"] == "image"]
        assert image["pixels"] == f"{width}x{height}"
        response = await page.request.get(urljoin(app_url, image["url"]))
        assert response.ok
        assert hashlib.sha256(await response.body()).hexdigest() == spec["source_sha256"]

        frame = (await call("create_frame", {"name": "PULSE-84", "x": 0, "y": 0, "width": width,
                                             "height": height, "children": [image["id"]]}))["id"]
        await call("update_shapes", {"updates": [{"id": image["id"], "x": 0, "y": 0,
                                                 "width": width, "height": height}]})
        await native_export(page, frame, output / "before.png", call)

        async def add(kind, args, name):
            shape_id = (await call(kind, {"frame": frame, **args}))["id"]
            definitions[name] = {"id": shape_id, "tool": kind, "args": args}
            return shape_id

        async def rect(x, y, w, h, fill, name):
            return await add("add_shape", {"kind": "rect", "x": x, "y": y,
                                          "width": w, "height": h, "fill": fill}, name)

        await rect(cover_x, cover_y, cover_right-cover_x, cover_bottom-cover_y, colors["background"], "cover")
        for y in range(cover_y + spec["scanline_spacing"], cover_bottom, spec["scanline_spacing"]):
            await rect(cover_x, y, cover_right-cover_x, 2, colors["scanline"], f"scanline-{y}")
        for index, x in enumerate(columns):
            color = colors["playhead"] if index == spec["playhead_boundary"] else colors["rail"]
            await rect(x-half_rail, grid_y, spec["rail_width"], grid_bottom-grid_y, color, f"vertical-{index}")
        for index, y in enumerate(rows):
            await rect(grid_x, y-half_rail, grid_right-grid_x, spec["rail_width"], colors["rail"], f"horizontal-{index}")
        for col, (x0, x1) in enumerate(zip(columns, columns[1:]), start=1):
            await add("add_text", {"text": str(col), "x": x0, "y": spec["label_y"], "width": x1-x0,
                                   "font_size": spec["font_size"], "font": "monospace",
                                   "color": colors["label"], "align": "center"}, f"label-{col}")
        lit = {(row, col) for row, typed in enumerate(spec["rows"], start=1) for col in typed}
        inset = spec["active_inset"]
        for row, col in sorted(lit):
            x0, x1 = columns[col-1:col+1]
            y0, y1 = rows[row-1:row+1]
            bloom = inset - 3
            await rect(x0+bloom, y0+bloom, x1-x0-2*bloom, y1-y0-2*bloom, colors["glow"], f"glow-{row}-{col}")
            await rect(x0+inset, y0+inset, x1-x0-2*inset, y1-y0-2*inset, colors["lit"], f"cell-{row}-{col}")

        before_reload = await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id))",
                                            [row["id"] for row in definitions.values()])
        for shape, definition in zip(before_reload, definitions.values()):
            args = definition["args"]
            assert shape["parentId"] == frame
            assert (shape["x"], shape["y"], shape["props"]["w"]) == (args["x"], args["y"], args["width"])
            if definition["tool"] == "add_text":
                assert shape["type"] == "ca-text" and shape["props"]["text"] == args["text"]
                assert shape["props"]["align"] == "center"
            else:
                assert shape["type"] == "ca-shape" and shape["props"]["h"] == args["height"]

        async def saved():
            res = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
            if not res.ok:
                return None
            state = await res.json()
            serialized = json.dumps(state)
            return state if all(row["id"] in serialized for row in definitions.values()) else None

        snapshot = None
        for _ in range(50):
            snapshot = await saved()
            if snapshot:
                break
            await page.wait_for_timeout(100)
        assert snapshot, "the normal project save never contained the overlay"
        (output / "project-snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")

        ws_forward.clear()
        mcp_commands._pages.clear()
        await page.goto(app_url + f"?project={project}")
        await page.wait_for_function("() => !!window.__caEditor")
        await _bind_open_project(page)
        reopened = await call("get_canvas", {})
        assert set(row["id"] for row in definitions.values()) <= {shape["id"] for shape in reopened["shapes"]}
        label = definitions["label-16"]["id"]
        cell = next(definitions[key] for key in definitions if key.startswith("cell-"))
        await call("update_shapes", {"updates": [{"id": label, "text": "STEP"}, {"id": cell["id"], "opacity": 0.5}]})
        await expect(page.get_by_text("STEP", exact=True)).to_be_visible()
        assert await page.evaluate("id => window.__caEditor.getShape(id).opacity", cell["id"]) == 0.5
        await call("update_shapes", {"updates": [{"id": label, "text": "16"}, {"id": cell["id"], "opacity": 1}]})
        await expect(page.locator(".tl-shape").get_by_text("STEP", exact=True)).to_have_count(0)

        await call("focus", {"ids": [frame]})
        await page.screenshot(path=output / "native-canvas.png", animations="disabled")
        await native_export(page, frame, output / "edited.png", call, output / "native-export-1x.png")
        result = pixels_pass(output / "before.png", output / "edited.png", spec, columns, rows, lit)
        assert not mock_ws["submits"] and not mock_ws["quotes"]
        result.update({"source_sha256": spec["source_sha256"], "baseline_export_sha256": digest(output / "before.png"),
                       "edited_sha256": digest(output / "edited.png"), "canvas_pixels": spec["canvas"],
                       "project_reopened": True, "label_and_cell_edits_roundtripped": True,
                       "canvas_tools": sorted({row["tool"] for row in definitions.values()} |
                                              {"create_frame", "update_shapes", "focus", "get_canvas"}),
                       "vertical_borders": len(columns), "horizontal_borders": len(rows),
                       "column_labels": [str(i) for i in range(1, len(columns))],
                       "lit_cells": [[row, col] for row, col in sorted(lit)],
                       "provider_submits": len(mock_ws["submits"]), "provider_quotes": len(mock_ws["quotes"])})
        (output / "evidence.json").write_text(json.dumps(result, indent=2) + "\n")
        await browser.close()
