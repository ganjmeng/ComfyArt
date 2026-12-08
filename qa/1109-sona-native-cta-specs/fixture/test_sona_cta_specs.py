"""Play the original-media SONA hero → specifications journey in native HTML Preview."""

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
PREVIEW_BUILD = {
    "head": "cab4557fec223042f625e2ec28fa5f4b2fe2d815",
    "tree": "83f6015edc36081c3ca34f221c6553316a8434b0",
    "dist": "bfb5aa1fd3ef4ba5900bf351c91148741928fe20",
}
HERO_SHA = "b3720f6077a18c3ab0c3a99b990e95837ced7dd59fa9a7cb8ccf90a32a549c6e"
SPECS_SHA = "39285344e90a7dd0880c6e0578d3bac487fe57f66678f9846aaab604603187d5"
PAID_PIXELS = [2560, 1440]
HERO_CROP = [1328, 96, 2488, 1256]
PROJECT = "sona-cta-specs-qa"
CURRENT_VALUES = ["铝镁合金 Aluminum-magnesium alloy", "360° 全向 360° omnidirectional", "24 小时 24 hours"]
NOTES = {
    "zh-CN": "概念示例数据。— 表示上一代资料未提供。",
    "en": "Concept data. — means information was not supplied for the previous model.",
}


def verify_png(path, digest):
    raw = path.read_bytes()
    assert sha256(raw).hexdigest() == digest
    with Image.open(BytesIO(raw)) as image:
        assert image.format == "PNG" and list(image.size) == PAID_PIXELS


def previous_note_ink(path, out):
    """Measure the dark footer on the original paid raster at the same mobile widths."""
    measurements = {}
    with Image.open(path) as original:
        for width in (320, 390):
            scaled = original.convert("RGB").resize((width, round(width * 9 / 16)), Image.Resampling.LANCZOS)
            x1, x2 = round(width * .375), round(width * .66)
            y1, y2 = round(width * .47), round(width * .51)
            rows = [y for y in range(y1, y2)
                    if sum(max(scaled.getpixel((x, y))) < 100 for x in range(x1, x2)) > 1]
            measurements[str(width)] = max(rows) - min(rows) + 1
            if width == 390:
                scaled.save(out / "390-before-paid-specs.png", optimize=True)
    assert measurements == {"320": 6, "390": 7}
    return measurements


def segment_ink(screenshot):
    """Return contiguous lines of light glyph pixels. Ignore horizontal speckle."""
    with Image.open(BytesIO(screenshot)) as png:
        image = png.convert("RGB")
        line_heights = []
        current = 0
        for y in range(image.height):
            ink = sum(min(image.getpixel((x, y))) >= 150 for x in range(image.width))
            if ink >= 2:
                current += 1
            elif current:
                line_heights.append(current)
                current = 0
        if current:
            line_heights.append(current)
    return line_heights


def contrast(foreground, background):
    def luminance(rgb):
        components = [value / 255 for value in rgb]
        linear = [val / 12.92 if val <= .04045 else ((val + .055) / 1.055) ** 2.4 for val in components]
        return sum(val * weight for val, weight in zip(linear, (.2126, .7152, .0722), strict=True))

    foreground, background = sorted((luminance(foreground), luminance(background)))
    return (background + .05) / (foreground + .05)


async def test_native_sona_cta_to_specifications(app_url, mock_ws, ws_forward):
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins == list(PREVIEW_BUILD.values())
    original = Path(os.environ["SONA_CTA_HERO"])
    paid_specs = Path(os.environ["SONA_CTA_PAID_SPECS"])
    out = Path(os.environ["SONA_CTA_OUT"])
    verify_png(original, HERO_SHA)
    verify_png(paid_specs, SPECS_SHA)
    write_settings(**{"enable-mcp": True})
    evidence = {
        "build": PREVIEW_BUILD,
        "scope": "Native sandboxed HTML Preview prototype. No website deployment or supplier generation.",
        "hero": {"source_sha256": HERO_SHA, "original_px": PAID_PIXELS, "visible_crop_xyxy": HERO_CROP},
        "paid_specs": {"source_sha256": SPECS_SHA, "original_px": PAID_PIXELS,
                       "scaled_bilingual_note_ink_px": previous_note_ink(paid_specs, out)},
        "viewports": {},
    }

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1504, "height": 964}, locale="en-US",
                                            reduced_motion="reduce", device_scale_factor=1)
        external = []

        async def deny_external(route):
            external.append(urlsplit(route.request.url).netloc)
            await route.abort()

        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), deny_external)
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

        async def check_canvas_source():
            [source] = [shape for shape in (await tool("get_canvas", {}))["shapes"] if shape["type"] == "image"]
            assert source["pixels"] == "2560x1440"
            asset_url = urljoin(app_url, source["url"])
            origin = urlsplit(app_url)
            assert (urlsplit(asset_url).scheme, urlsplit(asset_url).netloc) == (origin.scheme, origin.netloc)
            response = await page.request.get(asset_url, max_redirects=0)
            assert response.ok and sha256(await response.body()).hexdigest() == HERO_SHA
            return origin, asset_url

        await page.locator("input[type=file][accept*=image]").first.set_input_files(original)
        await page.locator(".tl-image").first.wait_for()
        origin, asset_url = await check_canvas_source()
        html = (FIXTURE / "sona.html").read_text().replace("__ASSET_URL__", escape(asset_url, quote=True))
        html = html.replace("__ASSET_ORIGIN__", f"{origin.scheme}://{origin.netloc}")
        native = await tool("place_html", {"html": html, "name": "SONA Mini 2 · 首屏与规格",
                                            "width": 1280, "height": 800, "x": 2800, "y": 0})
        shape = native["id"]
        iframe = page.locator(".ca-htmlpreview iframe")

        async def check_frame(width, height, *, reopen=False):
            await page.set_viewport_size({"width": 1504, "height": 964})
            await tool("focus", {"ids": [shape]})
            await page.get_by_role("button", name="Preview", exact=True).click(timeout=7000)
            await iframe.wait_for()
            await page.set_viewport_size({"width": width + 64, "height": height + 64})
            assert await iframe.get_attribute("sandbox") == "allow-scripts"
            frame = await (await iframe.element_handle()).content_frame()
            assert frame is not None
            await frame.wait_for_function("""width => {
                const img = document.querySelector('img');
                return innerWidth === width && img.complete && img.naturalWidth > 0;
            }""", arg=width)
            await frame.evaluate("document.fonts.ready")
            hero = await frame.evaluate("""() => {
                const image = document.querySelector('.product img');
                const outer = image.parentNode.getBoundingClientRect();
                const inner = image.getBoundingClientRect();
                const scale = inner.width / image.naturalWidth;
                const sourceLeft = (outer.left - inner.left) / scale;
                const sourceTop = (outer.top - inner.top) / scale;
                return {
                    width: innerWidth, height: innerHeight, scroll_width: document.documentElement.scrollWidth,
                    natural_px: [image.naturalWidth, image.naturalHeight],
                    crop_xyxy: [sourceLeft, sourceTop, sourceLeft + outer.width/scale, sourceTop + outer.height/scale],
                    start_scroll_y: scrollY, cta: document.querySelector('.cta').getBoundingClientRect().toJSON(),
                };
            }""")
            assert hero["width"] == hero["scroll_width"] == width and hero["height"] == height
            assert hero["start_scroll_y"] == 0 and hero["natural_px"] == PAID_PIXELS
            assert max(abs(actual - wanted) for actual, wanted in zip(hero["crop_xyxy"], HERO_CROP, strict=True)) < .5
            assert hero["cta"]["height"] >= 44 and hero["cta"]["bottom"] < height
            if width == 390 and not reopen:
                await iframe.screenshot(path=out / "390-after-native-hero.png")

            cta = frame.get_by_role("link", name=re.compile("查看规格"))
            if reopen:
                await cta.focus()
                await cta.press("Enter")
            else:
                await cta.click()
            await frame.wait_for_function("""() => location.hash === '#spec-heading' && scrollY > 0
              && document.activeElement.id === 'spec-heading'""", timeout=4500)
            values = await frame.evaluate(r"""() => {
                const note = document.querySelector('#caption-note');
                const heading = document.querySelector('#spec-heading').getBoundingClientRect();
                const rows = Array.from(document.querySelectorAll('tbody tr'), row =>
                  Array.from(row.cells, cell => cell.innerText.replace(/\s+/g, ' ').trim()));
                const boundedText = [...document.querySelectorAll('th, td, .note span')].every(node => {
                    const range = document.createRange();
                    range.selectNodeContents(node);
                    const text = range.getBoundingClientRect();
                    const box = node.getBoundingClientRect();
                    return text.left >= box.left - 1 && text.right <= box.right + 1 &&
                      text.top >= box.top - 1 && text.bottom <= box.bottom + 1;
                });
                const sound = document.querySelector('tbody tr:nth-child(2) td:last-child span');
                const soundWord = document.createRange();
                soundWord.setStart(sound.firstChild, sound.textContent.indexOf('omnidirectional'));
                soundWord.setEnd(sound.firstChild, sound.textContent.length);
                const rgb = text => text.match(/\d+/g).map(Number);
                return {scroll_width: document.documentElement.scrollWidth,
                  fragment: location.hash, scroll_y: scrollY, heading_top_px: heading.top, rows, boundedText,
                  sound_word_line_count: soundWord.getClientRects().length,
                  foreground: rgb(getComputedStyle(note).color), background: rgb(getComputedStyle(document.body).backgroundColor)};
            }""")
            assert values["scroll_width"] == width and values["boundedText"]
            assert values["sound_word_line_count"] == 1
            assert 0 <= values["heading_top_px"] <= 84
            assert [row[1] for row in values["rows"]] == ["—"] * 3
            assert [row[2] for row in values["rows"]] == CURRENT_VALUES
            await expect(frame.get_by_role("columnheader", name="SONA Mini 2", exact=True)).to_be_visible()
            note = frame.locator("#caption-note")
            note_box = await note.bounding_box()
            frame_box = await iframe.bounding_box()
            assert note_box["y"] >= frame_box["y"]
            assert note_box["y"] + note_box["height"] <= frame_box["y"] + frame_box["height"]
            if not reopen:
                image_format = "png" if width < 500 else "jpeg"
                suffix = "png" if image_format == "png" else "jpg"
                await iframe.screenshot(path=out / f"{width}-after-native-specs.{suffix}", type=image_format)
            ink = {}
            for language, message in NOTES.items():
                span = note.locator(f"span[lang='{language}']")
                await expect(span).to_have_text(message)
                ink[language] = segment_ink(await span.screenshot())
                assert ink[language] and min(ink[language]) >= 12
            values["contrast"] = round(contrast(values.pop("foreground"), values.pop("background")), 2)
            assert values["contrast"] >= 4.5
            values["note_ink_px_by_line"] = ink
            values["hero"] = hero
            values["activation"] = "keyboard_enter" if reopen else "pointer_click"
            await page.get_by_title("Close preview").click()
            return values

        for width, height in ((320, 760), (390, 844), (1280, 800)):
            evidence["viewports"][str(width)] = await check_frame(width, height)
        for _ in range(50):
            saved = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
            assert saved.ok
            if shape in json.dumps(await saved.json()):
                break
            await page.wait_for_timeout(100)
        else:
            raise AssertionError("SONA prototype HTML did not persist in the project")
        ws_forward.clear()
        mcp_commands._pages.clear()
        await page.goto(app_url + f"?project={project}")
        await page.wait_for_function("() => !!window.__caEditor")
        await _bind_open_project(page)
        _, reopened_url = await check_canvas_source()
        assert reopened_url == asset_url
        evidence["viewports"]["390_reopened"] = await check_frame(390, 844, reopen=True)
        assert not mock_ws["submits"] and not mock_ws["quotes"] and not external
        evidence.update(csp_scope="app asset origin only", iframe_sandbox="allow-scripts", project_reopened=True,
                        canvas_hero_sha_after_reopen=HERO_SHA, supplier_quotes=0, supplier_submits=0,
                        external_browser_requests=0, new_provider_spend_usd=0, tool_calls=tool_calls,
                        images={path.name: sha256(path.read_bytes()).hexdigest() for path in sorted(out.glob("*"))
                                if path.suffix in (".png", ".jpg")})
        (out / "receipt.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
