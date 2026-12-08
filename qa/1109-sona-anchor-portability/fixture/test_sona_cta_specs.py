"""Identify actual same-fragment navigation in native and portable SONA HTML."""

from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from playwright.async_api import async_playwright

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


HERE = Path(__file__).parent
HEAD = "cab4557fec223042f625e2ec28fa5f4b2fe2d815"
SOURCE_SHA = "b3720f6077a18c3ab0c3a99b990e95837ced7dd59fa9a7cb8ccf90a32a549c6e"
PROJECT = "sona-portability-qa"
TARGET = "#spec-heading"


def local_ref(url):
    parsed = urlsplit(url)
    result = f"{parsed.scheme}:{parsed.path}" if parsed.scheme == "about" else parsed.path
    return result + (f"#{parsed.fragment}" if parsed.fragment else "")


async def observe(frame):
    state = await frame.evaluate("""() => ({
        url: location.href, base: document.baseURI, hash: location.hash, scroll_y: scrollY,
        active: document.activeElement?.id || '',
        targetExists: !!document.querySelector('#spec-heading'),
        destination: document.querySelector('.cta')?.href || '',
        attr: document.querySelector('.cta')?.getAttribute('href') || '',
        hero_loaded: document.querySelector('.product img')?.naturalWidth === 2560,
    })""")
    for key in ("url", "base", "destination"):
        state[key] = local_ref(state[key])
    state["arrived"] = bool(state["hash"] == TARGET and state["targetExists"] and state["scroll_y"] > 0
                            and state["active"] == "spec-heading")
    return state


async def test_sona_fragment_preview_inline_and_standalone(app_url, mock_ws, ws_forward):
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins[0] == HEAD
    original = Path(os.environ["SONA_CTA_HERO"])
    out = Path(os.environ["SONA_CTA_OUT"])
    assert sha256(original.read_bytes()).hexdigest() == SOURCE_SHA
    write_settings(**{"enable-mcp": True})
    evidence = {"pins": dict(zip(("head", "tree", "dist"), pins, strict=True)), "hero_source_sha256": SOURCE_SHA}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1504, "height": 964}, locale="en-US",
                                            reduced_motion="reduce", device_scale_factor=1)
        external = []

        async def deny_outside(route):
            external.append(urlsplit(route.request.url).netloc)
            await route.abort()

        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), deny_outside)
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
        ask_count = 0

        async def tool(name, args):
            nonlocal ask_count
            ask_count += 1
            response = await page.request.post(urljoin(app_url, f"/api/comfyart/mcp?project={project}"), data={
                "jsonrpc": "2.0", "id": ask_count, "method": "tools/call",
                "params": {"name": name, "arguments": args},
            })
            assert response.ok
            answer = await response.json()
            assert "error" not in answer, answer
            result = answer["result"]
            assert not result.get("isError"), result
            [content] = result["content"]
            return json.loads(content["text"])

        await page.locator("input[type=file][accept*=image]").first.set_input_files(original)
        await page.locator(".tl-image").first.wait_for()
        [asset] = [item for item in (await tool("get_canvas", {}))["shapes"] if item["type"] == "image"]
        asset_url = urljoin(app_url, asset["url"])
        origin = urlsplit(app_url)
        assert urlsplit(asset_url).netloc == origin.netloc
        receipt = await page.request.get(asset_url, max_redirects=0)
        assert receipt.ok and sha256(await receipt.body()).hexdigest() == SOURCE_SHA
        original_markup = (HERE / "sona.html").read_text()
        html = original_markup.replace("__ASSET_URL__", escape(asset_url, quote=True))
        html = html.replace("__ASSET_ORIGIN__", f"{origin.scheme}://{origin.netloc}")

        async def check(frame, key, *, arrives, screenshot=None):
            await frame.wait_for_function("() => document.querySelector('.product img')?.naturalWidth === 2560")
            await frame.evaluate("document.fonts.ready")
            before = await observe(frame)
            assert before["hero_loaded"] and before["targetExists"] and before["scroll_y"] == 0
            await frame.get_by_role("link", name=re.compile("查看规格")).click(no_wait_after=True)
            if arrives:
                await frame.wait_for_function("() => scrollY > 0 && document.activeElement.id === 'spec-heading'")
            else:
                await frame.wait_for_function("() => location.protocol === 'http:'", timeout=5000)
            after = await observe(frame)
            evidence[key] = {"before": before, "after": after}
            assert after["arrived"] is arrives, evidence[key]
            if screenshot:
                await screenshot(path=out / f"{key}.png")

        standalone = await context.new_page()
        await standalone.set_viewport_size({"width": 390, "height": 844})
        standalone_url = urljoin(app_url, "/sona-portability-qa.html")
        await standalone.route(standalone_url, lambda route: route.fulfill(status=200, content_type="text/html", body=html))
        await standalone.goto(standalone_url)
        await check(standalone.main_frame, "standalone_standard", arrives=True, screenshot=standalone.screenshot)
        await standalone.close()

        async def check_native(variant, markup, arrives):
            native = await tool("place_html", {"html": markup, "name": f"SONA {variant}",
                                               "width": 800, "height": 600, "x": 2800, "y": 0})
            await tool("focus", {"ids": [native["id"]]})
            await page.get_by_role("button", name="Preview", exact=True).click()
            overlay = page.locator(".ca-htmlpreview iframe")
            await overlay.wait_for()
            assert await overlay.get_attribute("sandbox") == "allow-scripts"
            await page.set_viewport_size({"width": 454, "height": 908})
            frame = await (await overlay.element_handle()).content_frame()
            assert frame
            await check(frame, f"preview_{variant}", arrives=arrives, screenshot=overlay.screenshot)
            await page.get_by_title("Close preview").click()
            await page.set_viewport_size({"width": 1504, "height": 964})
            await tool("focus", {"ids": [native["id"]]})
            await page.get_by_role("button", name="Interact", exact=True).click()
            inline = page.locator(f'iframe.ca-embed__html[title="SONA {variant}"]')
            await inline.wait_for()
            assert await inline.get_attribute("sandbox") == "allow-scripts"
            frame = await (await inline.element_handle()).content_frame()
            assert frame
            await check(frame, f"inline_{variant}", arrives=arrives, screenshot=inline.screenshot)
            await page.keyboard.press("Escape")

        await check_native("explicit_srcdoc", html.replace('href="#spec-heading"', 'href="about:srcdoc#spec-heading"'), True)
        await check_native("standard", html, False)
        assert not external and not mock_ws["submits"] and not mock_ws["quotes"]
        evidence.update(provider_quotes=0, provider_submits=0, non_loopback_browser_requests=0,
                        screenshot_sha256={file.name: sha256(file.read_bytes()).hexdigest()
                                           for file in sorted(out.glob("*.png"))})
        (out / "receipt.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
