"""Exercise the native place_html sandbox with the archived SONA specification layout."""

from hashlib import sha256
from html import escape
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
SOURCE_SHA256 = "9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5"
SOURCE_PIXELS = [2224, 1664]
PROJECT = "sona-native-spec-qa"


async def test_sona_spec(app_url, mock_ws, ws_forward):
    pin = json.loads((FIXTURE / "pin.json").read_text())
    actual = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True)
    assert actual.splitlines() == [pin[key] for key in ("head", "tree", "dist")]
    original = Path(os.environ["SONA_COMPANION_ASSET"])
    out = Path(os.environ["SONA_COMPANION_OUT"])
    raw = original.read_bytes()
    assert sha256(raw).hexdigest() == SOURCE_SHA256
    with Image.open(BytesIO(raw)) as image:
        assert image.format == "PNG" and list(image.size) == SOURCE_PIXELS
    write_settings(**{"enable-mcp": True})
    evidence = {"pin": pin, "source_sha256": SOURCE_SHA256, "source_pixels": SOURCE_PIXELS, "viewports": {}}

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1504, "height": 964}, locale="en-US",
                                            reduced_motion="reduce")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("""
            localStorage.setItem("comfyart.lang", "en");
            localStorage.setItem("comfyart.theme", "dark");
            localStorage.setItem("comfyart.e2e", "1");
        """)
        await page.goto(app_url + f"?project={PROJECT}&new=1")
        await page.wait_for_function("() => !!window.__caEditor")
        project, _ = await _bind_open_project(page)
        tool_calls = []

        async def tool(name, arguments):
            tool_calls.append(name)
            response = await page.request.post(urljoin(app_url, f"/api/comfyart/mcp?project={project}"), data={
                "jsonrpc": "2.0", "id": len(tool_calls), "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            })
            assert response.ok, response.status
            message = await response.json()
            assert "error" not in message, message
            result = message["result"]
            assert not result.get("isError"), result
            [content] = result["content"]
            return json.loads(content["text"])

        await page.locator("input[type=file][accept*=image]").first.set_input_files(original)
        await page.locator(".tl-image").first.wait_for()
        [asset] = [shape for shape in (await tool("get_canvas", {}))["shapes"] if shape["type"] == "image"]
        assert asset["pixels"] == "2224x1664"
        asset_url = urljoin(app_url, asset["url"])
        origin = urlsplit(app_url)
        assert (urlsplit(asset_url).scheme, urlsplit(asset_url).netloc) == (origin.scheme, origin.netloc)
        source_check = await page.request.get(asset_url, max_redirects=0)
        assert source_check.ok and sha256(await source_check.body()).hexdigest() == SOURCE_SHA256
        template = (FIXTURE / "sonaspec.html").read_text()
        html = template.replace("__ASSET_URL__", escape(asset_url, quote=True)).replace("__ASSET_ORIGIN__",
                                                                                         f"{origin.scheme}://{origin.netloc}")
        native = await tool("place_html", {"html": html, "name": "SONA Mini 2 · 规格对比",
                                            "width": 1280, "height": 800, "x": 1700, "y": 0})
        shape = native["id"]
        await tool("focus", {"ids": [shape]})
        iframe = page.locator(".ca-htmlpreview iframe")
        async def check_frame(width, height):
            await page.set_viewport_size({"width": 1504, "height": 964})
            await tool("focus", {"ids": [shape]})
            await page.get_by_role("button", name="Preview", exact=True).click(timeout=7000)
            await iframe.wait_for()
            await page.set_viewport_size({"width": width + 64, "height": height + 64})
            assert await iframe.get_attribute("sandbox") == "allow-scripts"
            frame = await (await iframe.element_handle()).content_frame()
            assert frame is not None
            await frame.wait_for_function("width => innerWidth === width && document.querySelector('img').complete", arg=width)
            values = await frame.evaluate("() => {\n              const img = document.querySelector('img');\n              const rows = Array.from(document.querySelectorAll('tbody tr'), row =>\n                Array.from(row.cells, cell => cell.innerText.replace(/\\s+/g,' ').trim()));\n              return {width:innerWidth, scrollWidth:document.documentElement.scrollWidth, rows,\n                      asset:[img.naturalWidth,img.naturalHeight], footer:document.querySelector('p').innerText};\n            }")
            assert values['width'] == values['scrollWidth'] == width
            assert values['asset'] == SOURCE_PIXELS
            assert [row[1] for row in values['rows']] == ['—'] * 3
            assert [row[2] for row in values['rows']] == [
                '铝镁合金 Aluminum-magnesium alloy', '360° 全向 360° omnidirectional', '24 小时 24 hours'
            ]
            assert 'Concept data' in values['footer']
            await expect(frame.get_by_role('columnheader', name='SONA Mini 2', exact=True)).to_be_visible()
            await iframe.screenshot(path=out / f'{width}-native-specification.png')
            await page.get_by_title('Close preview').click()
            return values

        evidence['viewports']['desktop'] = await check_frame(1280, 800)
        for _ in range(50):
            saved = await page.request.get(urljoin(app_url, f'/api/comfyart/projects/{project}'))
            assert saved.ok
            if shape in json.dumps(await saved.json()):
                break
            await page.wait_for_timeout(100)
        else:
            raise AssertionError('Specification HTML did not persist in the project')
        ws_forward.clear()
        mcp_commands._pages.clear()
        await page.goto(app_url + f'?project={project}')
        await page.wait_for_function('() => !!window.__caEditor')
        await _bind_open_project(page)
        evidence['viewports']['mobile_reopened'] = await check_frame(390, 844)
        assert not mock_ws['submits'] and not mock_ws['quotes']
        evidence.update(native_source_same_sha=True, project_reopened=True, supplier_quotes=0, supplier_submits=0,
                        new_provider_spend_usd=0, tool_calls=tool_calls)
        (out / 'receipt.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2)+'\n')
        await browser.close()
