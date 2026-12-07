"""Exercise the native place_html sandbox with the archived SOLA hero."""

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
HERO_SHA256 = "d934e7320f10ecd628fdf99ab32ca3887d601ddc8bf597f2554948ef7ecc1309"
HERO_PIXELS = [2560, 1440]
PROJECT = "sola-bilingual-native-qa"


async def test_sola_preview(app_url, mock_ws, ws_forward):
    pin = json.loads((FIXTURE / "pin.json").read_text())
    actual = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True)
    assert actual.splitlines() == [pin[key] for key in ("head", "tree", "dist")]
    original = Path(os.environ["SOLA_HERO"])
    out = Path(os.environ["SOLA_OUT"])
    raw = original.read_bytes()
    assert sha256(raw).hexdigest() == HERO_SHA256
    with Image.open(BytesIO(raw)) as image:
        assert image.format == "PNG" and list(image.size) == HERO_PIXELS
    write_settings(**{"enable-mcp": True})
    evidence = {"pin": pin, "source_sha256": HERO_SHA256, "source_pixels": HERO_PIXELS, "viewports": {}}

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
        assert asset["pixels"] == "2560x1440"
        asset_url = urljoin(app_url, asset["url"])
        origin = urlsplit(app_url)
        assert (urlsplit(asset_url).scheme, urlsplit(asset_url).netloc) == (origin.scheme, origin.netloc)
        source_check = await page.request.get(asset_url, max_redirects=0)
        assert source_check.ok and sha256(await source_check.body()).hexdigest() == HERO_SHA256
        template = (FIXTURE / "prototype.html").read_text()
        html = template.replace("__SOLA_IMAGE__", escape(asset_url, quote=True)).replace("__SOLA_ORIGIN__",
                                                                                         f"{origin.scheme}://{origin.netloc}")
        native = await tool("place_html", {"html": html, "name": "SOLA Hearth · bilingual prototype",
                                            "width": 1440, "height": 900, "x": 1700, "y": 0})
        shape = native["id"]
        await tool("focus", {"ids": [shape]})
        iframe = page.locator(".ca-htmlpreview iframe")
        preview_requests = []
        active_preview = None

        def record_request(request):
            if active_preview is not None and request.frame == active_preview:
                preview_requests.append((request.method, request.url))

        page.on("request", record_request)

        async def open_preview(width, height):
            nonlocal active_preview
            # The canvas selection toolbar is a desktop entry point. Resize the
            # real preview frame after opening it to check the site's narrow layout.
            outer = {"width": width + 64, "height": height + 64}
            await page.set_viewport_size(outer if width >= 700 else {"width": 1504, "height": 964})
            await tool("focus", {"ids": [shape]})
            await page.get_by_role("button", name="Preview", exact=True).click(timeout=7000)
            await iframe.wait_for()
            if width < 700:
                await page.set_viewport_size(outer)
            sandbox = await iframe.get_attribute("sandbox")
            assert sandbox == "allow-scripts"
            active_preview = await (await iframe.element_handle()).content_frame()
            assert active_preview is not None
            frame = active_preview
            await frame.wait_for_function("w => innerWidth === w && document.querySelector('#hero-image')?.naturalWidth > 0",
                                          arg=width)
            await frame.evaluate("async () => { await document.fonts.ready; await document.querySelector('#hero-image').decode(); }")
            await expect(frame.get_by_role("heading", level=1, name="SOLA Hearth")).to_be_visible()
            await page.wait_for_timeout(350)
            stats = await frame.evaluate("""() => {
                const hero = document.querySelector(".hero").getBoundingClientRect();
                const asset = document.querySelector("#hero-image");
                return {width:innerWidth, height:innerHeight, scrollWidth:document.documentElement.scrollWidth,
                        image:[asset.naturalWidth,asset.naturalHeight], heroTop:hero.top, heroBottom:hero.bottom,
                        menuTop:document.querySelector("#seasonal").getBoundingClientRect().top,
                        heroReserveCount:document.querySelectorAll(".hero a[href='#reserve']").length,
                        noMenuItemInHero:!document.querySelector(".hero [role=tablist]"),
                        langs:[document.documentElement.lang, ...new Set(Array.from(
                            document.querySelectorAll("[lang=en]")).map(el => el.lang))]};
            }""")
            assert stats["width"] == stats["scrollWidth"] == width and stats["height"] == height, stats
            assert stats["image"] == HERO_PIXELS and stats["heroTop"] == 0 and stats["heroBottom"] >= height
            assert stats["menuTop"] >= stats["heroBottom"] and stats["noMenuItemInHero"] and stats["heroReserveCount"] == 1
            assert stats["langs"] == ["zh-CN", "en"]
            return frame, stats

        async def booking(frame):
            await frame.locator('.hero a[href="#reserve"]').click()
            await expect(frame.locator("#reserve")).to_be_focused()
            await expect(frame.locator("#date")).to_be_visible()
            preview_button = frame.get_by_role("button", name=re.compile("预览订座"))
            status = frame.locator("#reservation-status")
            await preview_button.click()
            await expect(status).to_be_hidden()
            await frame.locator("#date").fill("2030-05-18")
            await frame.locator("#time").fill("18:30")
            await frame.locator("#party").select_option("2")
            await preview_button.click()
            await expect(status).to_be_visible()
            await expect(status).to_contain_text("未发送订座")
            await expect(status).to_contain_text("2030-05-18 · 18:30 · 2 guests")
            await expect(status).to_contain_text("No booking was sent.")

        desktop, desktop_stats = await open_preview(1440, 900)
        await page.screenshot(path=out / "01-desktop-native-hero.jpg", type="jpeg", quality=87)
        await desktop.locator('#site-links a[href="#seasonal"]').click()
        await expect(desktop.locator("#seasonal")).to_be_focused()
        await desktop.get_by_role("tab", name=re.compile("手工酸种")).click()
        await expect(desktop.locator("#panel-bread")).to_be_visible()
        await desktop.locator("#tab-bread").press("ArrowRight")
        await expect(desktop.locator("#tab-wine")).to_have_attribute("aria-selected", "true")
        await expect(desktop.locator("#panel-seafood")).to_be_hidden()
        await iframe.screenshot(path=out / "02-desktop-seasonal-menu.jpg", type="jpeg", quality=87)
        await desktop.locator('.site-footer a[href="#top"]').click()
        await booking(desktop)
        evidence["viewports"]["desktop"] = {**desktop_stats, "section_navigation": True, "keyboard_menu_tabs": True,
                                           "reservation_shows_local_preview": True}
        await page.get_by_title("Close preview").click()
        await iframe.wait_for(state="detached")

        for _ in range(50):
            rec = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
            assert rec.ok
            if shape in json.dumps(await rec.json()):
                break
            await page.wait_for_timeout(100)
        else:
            raise AssertionError("The normal project save did not contain the HTML prototype")
        ws_forward.clear()
        mcp_commands._pages.clear()
        await page.goto(app_url + f"?project={project}")
        await page.wait_for_function("() => !!window.__caEditor")
        await _bind_open_project(page)
        mobile, mobile_stats = await open_preview(390, 844)
        await iframe.screenshot(path=out / "03-mobile-hero.jpg", type="jpeg", quality=87)
        await expect(mobile.locator("#site-links")).to_be_hidden()
        await mobile.locator("#nav-toggle").click()
        await expect(mobile.locator("#nav-toggle")).to_have_attribute("aria-expanded", "true")
        await mobile.locator('#site-links a[href="#visit"]').click()
        await expect(mobile.locator("#visit")).to_be_focused()
        await expect(mobile.locator("#site-links")).to_be_hidden()
        await mobile.locator('.site-footer a[href="#top"]').click()
        await expect(mobile.locator("#top")).to_be_focused()
        await booking(mobile)
        await iframe.screenshot(path=out / "04-mobile-local-reservation.jpg", type="jpeg", quality=87)
        assert all(method == "GET" and url == asset_url for method, url in preview_requests), preview_requests
        assert not mock_ws["submits"] and not mock_ws["quotes"]

        evidence["viewports"]["mobile"] = {**mobile_stats, "navigation_opens_and_closes": True,
                                          "reservation_shows_local_preview": True,
                                          "opened_from_desktop_preview_toolbar": True}
        evidence.update({"project_reopened": True, "preview_sandbox": "allow-scripts", "tool_calls": tool_calls,
                         "reservation_network_posts": 0, "supplier_quotes": 0, "supplier_submits": 0,
                         "new_provider_spend_usd": 0, "hero_same_origin": True})
        (out / "receipt.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
