"""Identify actual same-fragment navigation in native and portable SONA HTML."""

from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from playwright.async_api import TimeoutError as BrowserTimeout, async_playwright

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


HERE = Path(__file__).parent
HEAD = os.environ["SONA_QA_HEAD"]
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
                                            reduced_motion="reduce", device_scale_factor=1, accept_downloads=True)
        external = []

        async def deny_outside(route):
            external.append(urlsplit(route.request.url).netloc)
            await route.abort()

        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), deny_outside)
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        async def open_canvas(label):
            page = await context.new_page()
            await page.add_init_script("""
                localStorage.setItem("comfyart.lang", "en");
                localStorage.setItem("comfyart.theme", "dark");
                localStorage.setItem("comfyart.e2e", "1");
            """)
            await page.goto(app_url + f"?project={PROJECT}-{label}&new=1")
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

            return page, tool

        page, tool = await open_canvas("asset")
        await page.locator("input[type=file][accept*=image]").first.set_input_files(original)
        await page.locator(".tl-image").first.wait_for()
        [asset] = [item for item in (await tool("get_canvas", {}))["shapes"] if item["type"] == "image"]
        asset_url = urljoin(app_url, asset["url"])
        origin = urlsplit(app_url)
        assert urlsplit(asset_url).netloc == origin.netloc
        receipt = await page.request.get(asset_url, max_redirects=0)
        assert receipt.ok and sha256(await receipt.body()).hexdigest() == SOURCE_SHA
        await page.close()
        original_markup = (HERE / "sona.html").read_text()
        html = original_markup.replace("__ASSET_URL__", escape(asset_url, quote=True))
        html = html.replace("__ASSET_ORIGIN__", f"{origin.scheme}://{origin.netloc}")

        async def check(frame, key, *, screenshot=None, canvas_iframe=None, canvas_page=None):
            await frame.wait_for_function("() => document.querySelector('.product img')?.naturalWidth === 2560")
            await frame.evaluate("document.fonts.ready")
            before = await observe(frame)
            assert before["hero_loaded"] and before["targetExists"] and before["scroll_y"] == 0
            link = frame.get_by_role("link", name=re.compile("查看规格"))
            if canvas_iframe:
                # The tldraw canvas scales the shape around the iframe's own viewport.
                # Convert the local anchor bounds to the actual browser input point.
                box = await canvas_iframe.bounding_box()
                position = await link.evaluate("""a => {
                    const r = a.getBoundingClientRect();
                    return { x: (r.left + r.width / 2) / innerWidth, y: (r.top + r.height / 2) / innerHeight };
                }""")
                x, y = box["x"] + box["width"] * position["x"], box["y"] + box["height"] * position["y"]
                assert await canvas_page.evaluate("([x,y]) => document.elementFromPoint(x,y)?.tagName === 'IFRAME'", [x,y])
                await canvas_page.mouse.click(x, y)
            else:
                await link.click(no_wait_after=True)
            try:
                await frame.wait_for_function("""() => location.hash === '#spec-heading' &&
                    (!document.querySelector('.product img') ||
                     (scrollY > 0 && document.activeElement.id === 'spec-heading'))""", timeout=5000)
            except BrowserTimeout:
                pass  # Retain actual dimensions, URL and screenshot even on the baseline.
            after = await observe(frame)
            evidence[key] = {"before": before, "after": after}
            if screenshot:
                await screenshot(path=out / f"{key}.png")

        standalone = await context.new_page()
        await standalone.set_viewport_size({"width": 390, "height": 844})
        standalone_url = urljoin(app_url, "/sona-portability-qa.html")
        await standalone.route(standalone_url, lambda route: route.fulfill(status=200, content_type="text/html", body=html))
        await standalone.goto(standalone_url)
        await check(standalone.main_frame, "standalone_standard", screenshot=standalone.screenshot)
        await standalone.close()

        async def stage(label, markup):
            page, tool = await open_canvas(label)
            shape = await tool("place_html", {"html": markup, "name": label, "width": 800, "height": 600, "x": 2800, "y": 0})
            await tool("focus", {"ids": [shape["id"]]})
            await page.wait_for_function("id => window.__caEditor.getOnlySelectedShape()?.id === id && window.__caEditor.getCameraState() === 'idle'",
                                         arg=shape["id"], timeout=5000)
            return page, shape["id"]

        async def start_frame(page, shape_id, label, mode):
            if mode == "preview":
                await page.get_by_role("button", name="Preview", exact=True).click()
                container = page.locator(".ca-htmlpreview iframe")
                await page.set_viewport_size({"width": 454, "height": 908})
            else:
                await page.get_by_role("button", name="Interact", exact=True).click()
                await page.wait_for_function("id => window.__caEditor.getEditingShapeId() === id", arg=shape_id, timeout=5000)
                container = page.locator(f'iframe.ca-embed__html[title="{label}"]')
            await container.wait_for()
            assert await container.get_attribute("sandbox") == "allow-scripts"
            active = await (await container.element_handle()).content_frame()
            assert active
            return container, active

        async def check_native(variant, markup):
            for mode in ("preview", "inline"):
                label = f"{variant}-{mode}"
                page, shape_id = await stage(label, markup)
                container, active = await start_frame(page, shape_id, label, mode)
                await check(active, f"{mode}_{variant}", screenshot=container.screenshot,
                            canvas_iframe=container if mode == "inline" else None, canvas_page=page)
                await page.close()
            label = f"{variant}-download"
            page, _ = await stage(label, markup)
            toolbar = page.locator(".ca-toolbar").filter(has_text=label)
            async with page.expect_download() as downloaded:
                await toolbar.get_by_title("Download", exact=True).click(timeout=5000)
            item = await downloaded.value
            exported = (await item.path()).read_bytes()
            assert exported == markup.encode()
            evidence[f"download_{variant}"] = {"name": item.suggested_filename, "sha256": sha256(exported).hexdigest(),
                                                "equals_authored_html_bytes": True}
            await page.close()

        async def check_links(markup, variant, base=False):
            for mode in ("preview", "inline"):
                label = f"{variant}-{mode}"
                page, shape_id = await stage(label, markup)
                container, active = await start_frame(page, shape_id, label, mode)
                await active.locator("#legacy-link").wait_for(timeout=5000)
                result = await active.evaluate("""() => ({
                    attrs: Object.fromEntries([...document.querySelectorAll('a[id]')].map(a => [a.id, a.getAttribute('href')])),
                    legacyHref: document.querySelector('#legacy-link').href,
                    image: document.querySelector('#relative-image').getAttribute('src'),
                    comment: document.querySelector('script[type="application/json"]').textContent,
                    template: document.querySelector('template').content.querySelector('a').getAttribute('href'),
                })""")
                result["legacyHref"] = local_ref(result["legacyHref"])
                result["exactAuthoredSrcdoc"] = await container.get_attribute("srcdoc") == markup
                if not base:
                    await active.locator("#legacy-link").click(no_wait_after=True)
                    try:
                        await active.wait_for_function("""() => location.hash === '#legacy' &&
                            (!document.querySelector('[name="legacy"]') || scrollY > 300)""", timeout=4000)
                    except BrowserTimeout:
                        pass
                    result["legacyArrival"] = await active.evaluate("""() => ({
                        sameDocument: location.protocol === 'about:',
                        hash: location.hash,
                        scroll: scrollY,
                        exists: !!document.querySelector('[name="legacy"]'),
                    })""")
                evidence[f"{variant}_{mode}"] = result
                await page.close()

        compatibility = """<!doctype html><html><head><title>Fragment links</title>__BASE__</head>
            <body><a id="legacy-link" href='&num;legacy'>Jump to a named anchor</a>
            <a id="relative" href="./docs?version=2#legacy">Relative</a>
            <a id="explicit" href="about:srcdoc#legacy">Explicit</a>
            <a id="target" href="#legacy" target="_blank">Target</a>
            <a id="target-named" href="#legacy" target="named-preview">Named context</a>
            <a id="target-self" href="#legacy" target="_self">Current context</a>
            <a id="download" href="#legacy" download>Download</a>
            <a id="scripted" href="#legacy" onclick="return false">Custom link</a>
            <img id="relative-image" src="./relative-demo.png" hidden alt="">
            <template><a href="#template">Inert link</a></template>
            <script type="application/json">{"markup":"<a href='#example'>"}</script>
            <div style="height:1200px"></div><a name="legacy">Named anchor</a><div style="height:900px"></div>
            </body></html>"""

        await check_native("explicit_srcdoc", html.replace('href="#spec-heading"', 'href="about:srcdoc#spec-heading"'))
        await check_native("standard", html)
        await check_native("self_target", html.replace('href="#spec-heading"', 'href="#spec-heading" target="_SeLf"'))
        await check_links(compatibility.replace("__BASE__", ""), "link_controls")
        await check_links(compatibility.replace("__BASE__", '<base href="/sona-authored/">'), "authored_base", base=True)
        assert not external and not mock_ws["submits"] and not mock_ws["quotes"]
        evidence.update(provider_quotes=0, provider_submits=0, non_loopback_browser_requests=0,
                        screenshot_sha256={file.name: sha256(file.read_bytes()).hexdigest()
                                           for file in sorted(out.glob("*.png"))})
        (out / "receipt.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
        for check_name in ("standalone_standard", "preview_explicit_srcdoc", "inline_explicit_srcdoc",
                           "preview_standard", "inline_standard", "preview_self_target", "inline_self_target"):
            assert evidence[check_name]["after"]["arrived"], (check_name, evidence[check_name])
        for mode in ("preview", "inline"):
            extra = evidence[f"link_controls_{mode}"]
            assert extra["attrs"] == {"legacy-link": "about:srcdoc#legacy", "relative": "./docs?version=2#legacy",
                                      "explicit": "about:srcdoc#legacy", "target": "#legacy",
                                      "target-named": "#legacy", "target-self": "about:srcdoc#legacy", "download": "#legacy",
                                      "scripted": "#legacy"}, extra
            assert extra["image"] == "./relative-demo.png" and extra["template"] == "#template"
            assert extra["comment"] == '{"markup":"<a href=\'#example\'>"}'
            assert extra["legacyArrival"]["sameDocument"] and extra["legacyArrival"]["exists"]
            assert extra["legacyArrival"]["hash"] == "#legacy" and extra["legacyArrival"]["scroll"] > 300
            base = evidence[f"authored_base_{mode}"]
            assert base["exactAuthoredSrcdoc"] and base["legacyHref"] == "/sona-authored/#legacy", base
