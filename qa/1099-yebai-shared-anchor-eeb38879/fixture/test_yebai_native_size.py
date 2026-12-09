"""Reopen a native, reversible 1536×2048 export from a byte-checked paid original."""

import asyncio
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
from test_a_class_fullapp_e2e_911 import _bind_open_project, ws_forward
from test_e2e_comment_edit import app_url, mock_ws


SIZE = (1536, 2048)
ANCHOR_SHA = "0b3c4e51f9d93905c2154a27ab7edf0dd0871745733a2d84fa1b42fa0ff32d1e"


def digest(value):
    return sha256(value).hexdigest()


def png_size(material):
    with Image.open(BytesIO(material)) as image:
        assert image.format == "PNG"
        image.verify()
        return image.size


async def raw_download(page, url):
    absolute = urljoin(page.url, url)
    assert urlsplit(absolute).hostname == "127.0.0.1"
    response = await page.request.get(absolute, max_redirects=0)
    assert response.ok
    return await response.body()


async def upload_original(page, filename, material, x):
    older = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().map(shape => shape.id)""")
    await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files({
        "name": filename, "mimeType": "image/png", "buffer": material,
    })
    image = await (await page.wait_for_function(r"""older => {
        const editor = window.__caEditor;
        return editor.getCurrentPageShapes().find(shape => shape.type === "image" && !older.includes(shape.id) &&
            /\/view[?]/.test(editor.getAsset(shape.props.assetId)?.props.src || ""));
    }""", arg=older, timeout=20000)).json_value()
    await page.evaluate("""({id, x}) => { window.__caEditor.updateShape({id, type:"image", x, y:0}); }""",
                        {"id": image["id"], "x": x})
    rel = await page.evaluate("assetId => window.__caEditor.getAsset(assetId).props.src", image["props"]["assetId"])
    assert await raw_download(page, rel) == material
    return image["id"]


async def test_exact_portrait_retains_original_and_reopens(app_url, mock_ws, ws_forward, monkeypatch):
    write_settings(**{"enable-mcp": True})
    out = Path(os.environ["MANUAL_QUOTE_OUT"])
    paid = Path(os.environ["YEB_MEDIA_RUN"])
    cover = (paid / "provider-original.png").read_bytes()
    reference = Path(os.environ["YEB_ANCHOR"]).read_bytes()
    supplier = json.loads((paid / "provider-original-receipt.json").read_text())
    left = json.loads((paid / "source-upload-receipt.json").read_text())
    assert digest(cover) == supplier["sha256"] and digest(reference) == left["source_sha256"] == ANCHOR_SHA
    assert png_size(reference) == (2048, 1152)
    width, height = png_size(cover)
    basis = min(width // 3, height // 4)
    crop_width, crop_height = (basis * 3, basis * 4)
    x, y = ((width - crop_width) // 2, (height - crop_height) // 2)
    crop = {"left": x / width, "top": y / height,
            "right": (x + crop_width) / width, "bottom": (y + crop_height) / height}
    assert crop_width >= 1536 and crop_height >= 2048, "paid original does not contain native-2K coverage"
    assert .99 <= crop_width / width <= 1 and .99 <= crop_height / height <= 1, "cropping exceeds 1 percent"
    monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins[0] == os.environ["YEB_PINNED_HEAD"]
    async with async_playwright() as p:
        engine = await p.chromium.launch()

        async def open_project(url):
            context = await engine.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN",
                                               service_workers="block", accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light');localStorage.setItem('comfyart.e2e','1')")
            await page.goto(url)
            await page.locator(".ca-composer__input").wait_for(timeout=12000)
            return context, page

        context, page = await open_project(app_url + "?project=p1099exactportrait&new=1")
        try:
            project, _ = await _bind_open_project(page)
            project_url = app_url + f"?project={project}"
            mcp = urljoin(app_url, f"/api/comfyart/mcp?project={project}")
            project_store = urljoin(app_url, f"/api/comfyart/projects/{project}")
            calls = []

            async def call(tool, args):
                calls.append({"tool": tool, "arguments": args})
                response = await page.request.post(mcp, data={
                    "jsonrpc": "2.0", "id": len(calls), "method": "tools/call",
                    "params": {"name": tool, "arguments": args},
                }, timeout=35000)
                payload = await response.json()
                assert response.ok and "error" not in payload and not payload["result"].get("isError"), payload
                return json.loads(payload["result"]["content"][0]["text"])

            source = await upload_original(page, "yebai-paid-original.png", cover, 0)
            anchor = await upload_original(page, "yebai-B-reference.png", reference, -2320)
            frame = (await call("create_frame", {"name": "野白电台 · 城市微徒步", "width": SIZE[0], "height": SIZE[1],
                                                 "x": width + 240, "y": 0}))["id"]
            child = (await call("place_image", {"id": source, "frame": frame, "x": 0, "y": 0,
                                               "width": SIZE[0], "height": SIZE[1], "crop": crop}))["id"]
            args = {"id": frame, "width": SIZE[0], "height": SIZE[1]}
            result = await call("export_artboard", args)
            assert result["status"] == "done" and result["format"] == "png"
            native = await raw_download(page, result["url"])
            assert png_size(native) == SIZE and digest(native) == result["sha256"]
            (out / "exact-delivery-1536x2048.png").write_bytes(native)
            with Image.open(BytesIO(native)) as preview:
                preview.thumbnail((390, 520), Image.Resampling.LANCZOS)
                preview.save(out / "delivery-390px.png")
            needed = [source, anchor, frame, child]
            saved = None
            async with asyncio.timeout(20):
                while saved is None:
                    stored = await page.request.get(project_store)
                    if stored.ok:
                        value = await stored.json()
                        records = value["document"]["store"]
                        if all(shape in records for shape in needed) and records[frame]["meta"].get("exported"):
                            saved = value["document"]
                            break
                    await asyncio.sleep(.1)
            records = saved["store"]
            assert records[source]["props"]["assetId"] == records[child]["props"]["assetId"]
            assert records[source]["parentId"] != frame and records[anchor]["parentId"] != frame
            assert records[child]["parentId"] == frame and records[frame]["props"]["w"] == SIZE[0]
            (out / "project-document.json").write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n")
            await page.evaluate("""ids => {
                const editor = window.__caEditor;
                editor.select(...ids);
                editor.zoomToSelection({animation:{duration:0}});
                editor.selectNone();
            }""", [anchor, source, frame])
            await expect(page.locator('.tl-shape[data-shape-type="image"] img')).to_have_count(3)
            await page.screenshot(path=out / "retained-B-native-artboard.jpg", quality=89, animations="disabled",
                                  mask=[page.get_by_test_id("ws-balance")])
            await context.close()
            ws_forward.clear()
            mcp_commands._pages.clear()
            context, page = await open_project(project_url)
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))", arg=needed, timeout=20000)
            await page.locator(".lm-loader").wait_for(state="detached", timeout=12000)
            await _bind_open_project(page)
            await page.evaluate("id => { window.__caEditor.select(id); }", frame)
            await page.get_by_title("导出画板", exact=True).click()
            modal = page.locator(".ca-modal__card").filter(has_text="导出选项")
            await modal.get_by_role("button", name="PNG", exact=True).click()
            await modal.get_by_role("button", name="1x", exact=True).click()
            await modal.get_by_role("checkbox").uncheck()
            await page.screenshot(path=out / "cold-reopen-1x-control.jpg", quality=89, animations="disabled",
                                  mask=[page.get_by_test_id("ws-balance")])
            async with page.expect_download() as downloaded:
                await modal.get_by_role("button", name="导出", exact=True).click()
            download = await downloaded.value
            cold = Path(await download.path()).read_bytes()
            assert cold == native
            for id_, raw in ((source, cover), (anchor, reference)):
                asset = await page.evaluate("""id => { const ed = window.__caEditor;
                    return ed.getAsset(ed.getShape(id).props.assetId).props.src; }""", id_)
                assert await raw_download(page, asset) == raw
            assert not mock_ws["quotes"] and not mock_ws["submits"]
            receipt = {"pins": pins, "task": supplier["task"], "source_sha256": supplier["sha256"],
                       "source_pixels": [width, height], "reference_sha256": ANCHOR_SHA,
                       "crop_pixels": [x, y, x + crop_width, y + crop_height], "output_pixels": list(SIZE),
                       "sampling_ratio": SIZE[0] / crop_width, "artboard_sha256": digest(native),
                       "cold_toolbar_sha256": digest(cold), "content_revision": result["content_revision"],
                       "originals_unchanged_after_reopen": True, "actual_spend_usd": "0", "calls": calls}
            (out / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        finally:
            await engine.close()
