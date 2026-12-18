"""Download the authored HTML and a ZIP containing its local canvas images."""

import json
import re
from html import escape
from pathlib import Path
from shutil import which
from urllib.parse import urljoin
from zipfile import ZipFile

import pytest

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import _png, app_url, mock_ws, pw  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "dist/index.html").is_file(), reason="needs built dist/")


async def test_html_download_and_local_image_zip(app_url, ws_forward):
    write_settings(**{"enable-mcp": True})
    source = _png(lambda draw: draw.rectangle((16, 24, 96, 128), fill=(80, 130, 200)))
    responsive = _png(lambda draw: draw.ellipse((10, 20, 40, 80), fill=(200, 130, 80)))
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(executable_path=which("chromium"))
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            context = await browser.new_context(accept_downloads=True, service_workers="block")
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(?::|/))"), lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            await page.goto(app_url + "?project=html-download&new=1")
            await page.locator(".ca-composer__mode").wait_for()
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            project, _ = await _bind_open_project(page)

            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files([
                {"name": "included.png", "mimeType": "image/png", "buffer": source},
                {"name": "responsive.png", "mimeType": "image/png", "buffer": responsive},
                {"name": "unused.png", "mimeType": "image/png", "buffer": _png(lambda draw: None)},
            ])
            image, other = await (await page.wait_for_function("""() => {
              const editor = window.__caEditor;
              const images = editor.getCurrentPageShapes().filter(shape => shape.type === 'image')
                .map(shape => ({ id: shape.id, src: editor.getAsset(shape.props.assetId)?.props.src }))
                .filter(({ src }) => src?.startsWith('/api/view?'));
              const find = name => images.find(({ src }) =>
                new URL(src, location.href).searchParams.get('filename') === name);
              return images.length === 3 && [find('included.png'), find('responsive.png')];
            }""")).json_value()
            hide_image = "id => { window.__caEditor.updateShape({ id, type: 'image', opacity: 0 }) }"
            escaped_url = escape(image["src"], quote=True)
            responsive_url = escape(other["src"], quote=True)
            markup = (
                '<!doctype html><html><head><meta charset="utf-8"><title>网页</title></head><body>'
                f'<a href="{escaped_url}">Image link</a>'
                f'<img alt="One" src="{escaped_url}"><img alt="Two" src="{escaped_url}">'
                '<template id="menu"><a href="#dish">Details</a>'
                f'<picture><source media="(max-width: 480px)" sizes="100vw" srcset="{responsive_url} 320w, {escaped_url} 800w">'
                f'<source media="(min-width: 600px)" srcset="{responsive_url}">'
                f'<img alt="Responsive" src="{escaped_url}" srcset="{escaped_url} ,{responsive_url} 2x"></picture></template>'
                '<div id="dish"></div><script>document.body.append(document.querySelector("template").content.cloneNode(true))</script>'
                f'<script>const originalImage = {json.dumps(image["src"])}</script></body></html>'
            )
            response = await page.request.post(urljoin(page.url, f"/api/comfyart/mcp?project={project}"), data={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "place_html", "arguments": {"html": markup, "name": "Landing"}},
            })
            assert response.ok
            result = (await response.json())["result"]
            assert not result["isError"], result
            shape_id = json.loads(result["content"][0]["text"])["id"]
            await page.evaluate("id => { window.__caEditor.select(id) }", shape_id)

            toolbar = page.locator(".ca-toolbar").filter(has_text="Landing")
            original = toolbar.get_by_role("button", name="Download", exact=True)
            with_images = toolbar.get_by_role("button", name="Download HTML with images (.zip)", exact=True)
            async with page.expect_download() as plain_download:
                await original.click()
            plain = await plain_download.value
            assert plain.suggested_filename == "Landing.html"
            assert (await plain.path()).read_bytes() == markup.encode()

            dialog = page.get_by_role("dialog").filter(has=page.get_by_role("button", name="Download ZIP", exact=True))
            downloads = []
            page.on("download", lambda download: downloads.append(download.suggested_filename))
            await with_images.click()
            await pw.expect(dialog.locator("img")).to_have_count(2)
            for thumbnail in await dialog.locator("img").all():
                await pw.expect(thumbnail).to_be_visible()
            await dialog.get_by_role("button", name="Cancel", exact=True).click()
            await pw.expect(dialog).to_be_hidden()
            assert downloads == []

            await with_images.click()
            async with page.expect_download() as zip_download:
                await dialog.get_by_role("button", name="Download ZIP", exact=True).click()
            archive = await zip_download.value
            assert archive.suggested_filename == "Landing.zip"
            with ZipFile(await archive.path()) as saved:
                assert sorted(saved.namelist()) == ["assets/1.png", "assets/2.png", "index.html"]
                assert saved.read("assets/1.png") == source
                assert saved.read("assets/2.png") == responsive
                expected = (
                    markup.replace(f'src="{escaped_url}"', 'src="./assets/1.png"')
                    .replace(f'srcset="{responsive_url}"', 'srcset="./assets/2.png"')
                    .replace(f'{escaped_url} ,{responsive_url} 2x', './assets/1.png, ./assets/2.png 2x')
                    .replace(f'{responsive_url} 320w, {escaped_url} 800w', './assets/2.png 320w, ./assets/1.png 800w')
                )
                assert saved.read("index.html") == expected.encode()

            assert await page.evaluate("id => window.__caEditor.getShape(id).props.html", shape_id) == markup
            open_preview = toolbar.get_by_role("button", name="Preview", exact=True)
            await open_preview.press("Enter")
            preview = page.locator(".ca-htmlpreview iframe")
            await pw.expect(preview).to_have_attribute("srcdoc", markup.replace('href="#dish"', 'href="about:srcdoc#dish"'))
            await pw.expect(preview.content_frame.get_by_role("link", name="Details")).to_be_visible()
            close = page.get_by_title("Close Preview", exact=True)
            await pw.expect(close).to_be_focused()
            await page.keyboard.press("Tab")
            await pw.expect(preview.content_frame.get_by_role("link", name="Image link")).to_be_focused()
            await page.keyboard.press("Shift+Tab")
            await pw.expect(close).to_be_focused()
            await page.keyboard.press("Escape")
            await pw.expect(preview).to_have_count(0)
            await pw.expect(open_preview).to_be_focused()
            await open_preview.click()
            await close.click()
            await pw.expect(open_preview).to_be_focused()

            await open_preview.press("Enter")
            await page.get_by_role("dialog", name="Preview").click(position={"x": 5, "y": 5})
            await pw.expect(open_preview).to_be_focused()

            async with page.expect_download() as plain_after_zip:
                await original.click()
            assert (await (await plain_after_zip.value).path()).read_bytes() == markup.encode()

            await page.evaluate(hide_image, other["id"])
            await with_images.click()
            error = page.get_by_text("Use visible, uncropped images from this page to download a ZIP.", exact=True)
            await pw.expect(error).to_be_visible()
            await pw.expect(dialog).to_be_hidden()
            assert downloads == ["Landing.zip", "Landing.html"]
        finally:
            await browser.close()
