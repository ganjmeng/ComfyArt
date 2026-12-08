"""Small loopback probe for default, direct and clipboard PNG and PDF encoding."""
import asyncio
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

from PIL import Image
from playwright.async_api import async_playwright

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401

OUT = Path(os.environ["RASTER_EDGE_OUT"])


def pixels(path):
    with Image.open(path) as image:
        return {
            "format": image.format,
            "dimensions": list(image.size),
            "samples_rgb": [
                list(image.convert("RGB").getpixel((round(image.width * x), round(image.height * y))))
                for x, y in [(0.25, 0.25), (0.75, 0.67), (0.50, 0.50)]
            ],
        }


def file_info(content):
    return {"bytes": len(content), "sha256": sha256(content).hexdigest()}


def pdf_info(path):
    content = path.read_bytes()
    header = re.search(
        rb"/Subtype /Image /Width (\d+) /Height (\d+).*?/Length (\d+) >>\nstream\n",
        content, re.S,
    )
    assert header, "PDF image dictionary not found"
    width, height, length = map(int, header.groups())
    media = re.search(rb"/MediaBox \[0 0 (\d+) (\d+)\]", content)
    assert media, "PDF page MediaBox not found"
    embedded = content[header.end():header.end() + length]
    (OUT / "pdf-image.jpeg").write_bytes(embedded)
    child = subprocess.run(
        ["/usr/bin/pdftoppm", "-f", "1", "-l", "1", "-r", "72", "-singlefile",
         "-png", str(path), str(OUT / "pdf-render")],
        check=True, capture_output=True, text=True,
    )
    return {
        **file_info(content),
        "media_box_points": list(map(int, media.groups())),
        "xobject_dictionary_pixels": [width, height],
        "embedded_jpeg": {**pixels(BytesIO(embedded)), **file_info(embedded)},
        "poppler_render_72dpi": {
            **pixels(OUT / "pdf-render.png"),
            "stderr": child.stderr,
        },
    }


async def test_native_export_edges(app_url, mock_ws):
    write_settings(**{"memory-enabled": False, "proactive-memory": False,
                      "proactive-skills": False, "proactive-review": False, "enable-bot": False})
    head, tree, dist = subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True,
    ).splitlines()
    receipt = {"head": head, "tree": tree, "dist": dist}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(
            viewport={"width": 1200, "height": 850},
            permissions=["clipboard-read", "clipboard-write"],
            device_scale_factor=1,
            locale="en-US",
            accept_downloads=True,
            service_workers="block",
        )
        host = urlsplit(app_url).netloc

        async def local_only(route):
            if urlsplit(route.request.url).netloc != host:
                await route.abort()
            else:
                await route.continue_()

        await context.route(re.compile(r"^https?://"), local_only)
        await context.add_init_script(
            "localStorage.setItem('comfyart.e2e','1');"
            "localStorage.setItem('comfyart.lang','en');"
            "localStorage.setItem('comfyart.theme','light');"
        )
        async def select_frame():
            await page.evaluate("() => { window.__caEditor.select('shape:raster-edge-case') }")

        async def save_download(control, name):
            async with page.expect_download(timeout=12000) as event:
                await control.click()
            item = await event.value
            data = Path(await item.path()).read_bytes()
            path = OUT / name
            path.write_bytes(data)
            return path, data

        async def open_menu():
            await select_frame()
            point = await page.evaluate("""() => {
              const ed = window.__caEditor;
              const p = ed.pageToScreen({x:10,y:115});
              return {x:p.x,y:p.y};
            }""")
            await page.mouse.click(point["x"], point["y"], button="right")
            menu = page.get_by_test_id("context-menu")
            await menu.wait_for(timeout=5000)
            await menu.get_by_test_id("context-menu.copy-as-png").wait_for(timeout=5000)

        async def open_board():
            canvas_page = await context.new_page()
            canvas_page.set_default_timeout(10000)
            await canvas_page.goto(app_url)
            await canvas_page.get_by_role("button", name="New Project", exact=True).click(timeout=12000)
            await canvas_page.wait_for_function("Boolean(window.__caEditor)", timeout=20000)
            await canvas_page.evaluate("""() => {
              const ed = window.__caEditor;
              const id = 'shape:raster-edge-case';
              ed.createShape({id,type:'frame',x:0,y:0,
                props:{w:320,h:240,name:'Raster edge probe'}});
              ed.createShape({id:'shape:raster-red',type:'geo',parentId:id,x:32,y:26,
                props:{geo:'rectangle',w:100,h:75,color:'red',fill:'solid'}});
              ed.createShape({id:'shape:raster-blue',type:'geo',parentId:id,x:205,y:120,
                props:{geo:'rectangle',w:80,h:80,color:'blue',fill:'solid'}});
              ed.select(id);
              ed.zoomToSelection();
            }""")
            chat = canvas_page.get_by_title("Collapse chat", exact=True)
            if await chat.is_visible():
                await chat.click()
            return canvas_page

        async def open_export():
            export = page.locator(".ca-toolbar--frame").get_by_title("Export Artboard", exact=True)
            await export.click()
            dialog = page.locator(".ca-modal__card")
            await page.get_by_text("Export Options", exact=True).wait_for(timeout=5000)
            return dialog, dialog.get_by_role("button", name="Export", exact=True)

        try:
            page = await open_board()
            dialog, footer = await open_export()
            assert await dialog.get_by_role("button", name="PNG", exact=True).get_attribute("data-on") == "true"
            assert await dialog.get_by_role("button", name="2x", exact=True).get_attribute("data-on") == "true"
            path, data = await save_download(footer, "default-dialog-2x.png")
            receipt["default_dialog_png_2x"] = {**file_info(data), **pixels(path)}
            await page.close()

            page = await open_board()
            dialog, footer = await open_export()
            await dialog.get_by_role("button", name="PDF", exact=True).click()
            await dialog.get_by_role("button", name="1x", exact=True).click()
            assert await dialog.get_by_role("button", name="1x", exact=True).get_attribute("data-on") == "true"
            await page.screenshot(path=str(OUT / "pdf-options-1x.png"))
            pdf_path, _ = await save_download(footer, "pdf-dialog-1x.pdf")
            receipt["pdf_1x"] = pdf_info(pdf_path)
            await page.close()

            page = await open_board()
            await page.evaluate("navigator.clipboard.writeText('export-probe-empty')")
            await open_menu()
            await page.screenshot(path=str(OUT / "copy-and-direct-menu.png"))
            await page.get_by_test_id("context-menu.copy-as-png").click()
            async with asyncio.timeout(12):
                while True:
                    png_octets = await page.evaluate("""async () => {
                      const item = (await navigator.clipboard.read()).find(i => i.types.includes('image/png'));
                      if (!item) return null;
                      const blob = await item.getType('image/png');
                      return Array.from(new Uint8Array(await blob.arrayBuffer()));
                    }""")
                    if png_octets:
                        break
                    await asyncio.sleep(0.1)
            data = bytes(png_octets)
            path = OUT / "clipboard.png"
            path.write_bytes(data)
            receipt["clipboard_png"] = {**file_info(data), **pixels(path)}
            await page.close()

            page = await open_board()
            await open_menu()
            direct = page.get_by_test_id("context-menu.export-as-png")
            path, data = await save_download(direct, "direct-context-png.png")
            receipt["direct_context_png"] = {**file_info(data), **pixels(path)}
            await page.close()
        finally:
            receipt["provider_calls"] = len(mock_ws["quotes"]) + len(mock_ws["submits"])
            (OUT / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
            await context.close()
            await browser.close()
    assert receipt["provider_calls"] == 0
