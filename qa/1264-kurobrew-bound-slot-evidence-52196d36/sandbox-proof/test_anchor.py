"""Measure scriptless fragment links on loopback Chromium."""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

PAGE = """<!doctype html><html><body><main id=fixture-parent>Parent page</main></body></html>"""
PAGE_IN_FRAME = """<!doctype html><html><head><style>#grinder{margin-top:1200px}</style></head>
<body><nav><a href="#grinder">Grinder</a></nav><section id="grinder">磨豆机刀盘</section>
<script>document.documentElement.dataset.authoredScriptRan = 'yes'</script></body></html>"""


class AppPage(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE.encode())

    def log_message(self, *args):
        pass


async def measure(origin):
    report = {}
    async with async_playwright() as browser_driver:
        browser = await browser_driver.chromium.launch(executable_path="/usr/bin/chromium")
        report["browser"] = browser.version
        context = await browser.new_context()
        async def boundary(route):
            parsed = urlsplit(route.request.url)
            if parsed.scheme not in ("http", "https") or f"{parsed.scheme}://{parsed.netloc}" == origin:
                await route.continue_()
            else:
                await route.abort()
        await context.route("**/*", boundary)

        modes = ("protected-srcdoc", "protected-blob", "protected-blob-same-origin", "ordinary-srcdoc")
        for mode in modes:
            page = await context.new_page()
            page.set_default_timeout(4000)
            await page.goto(origin)
            url = await page.evaluate("""({mode, html}) => {
                const frame = document.createElement('iframe')
                frame.title = 'Fixture page'
                const sandbox = mode === 'ordinary-srcdoc' ? 'allow-scripts' : mode === 'protected-blob-same-origin' ? 'allow-same-origin' : '';
                frame.setAttribute('sandbox', sandbox)
                if (mode.startsWith('protected-blob')) {
                    frame.src = URL.createObjectURL(new Blob([html], {type:'text/html;charset=utf-8'}))
                } else {
                    frame.srcdoc = html
                }
                document.body.append(frame)
                return frame.getAttribute('src')
            }""", {"mode": mode, "html": PAGE_IN_FRAME})
            element = page.locator("iframe")
            frame = await (await element.element_handle()).content_frame()
            link = frame.get_by_role("link", name="Grinder")
            await link.wait_for()
            actual = {
                "sandbox": await element.get_attribute("sandbox"),
                "authored_script_ran": await frame.locator("html").evaluate('(node) => node.dataset.authoredScriptRan === "yes"'),
            }
            if mode != "ordinary-srcdoc":
                await frame.locator("html").evaluate("(node) => node.dataset.testDocument = 'original'")
                await link.click(no_wait_after=True)
                await page.wait_for_timeout(250)
                actual.update({
                    "fragment_kept_same_document": await frame.locator("html").evaluate("(node) => node.dataset.testDocument === 'original'"),
                    "retained_utf8_target": await frame.get_by_text("磨豆机刀盘", exact=True).count() == 1,
                    "browser_scrolled_to_target": await frame.evaluate("window.scrollY > 0"),
                    "frame_protocol": urlsplit(frame.url).scheme,
                    "fragment_in_url": frame.url.endswith("#grinder"),
                    "frame_became_parent_content": await frame.locator("#fixture-parent").count() == 1,
                })
                if mode == "protected-blob-same-origin":
                    assert frame.url == url + "#grinder"
                if mode.startswith("protected-blob"):
                    await page.evaluate("""() => {
                        const frame = document.querySelector('iframe')
                        URL.revokeObjectURL(frame.src)
                        frame.remove()
                    }""")
                    actual["blob_revoked"] = await page.evaluate('async url => { try { await fetch(url); return false } catch { return true } }', url)
            report[mode] = actual
            await page.close()
        await browser.close()
    red = report["protected-srcdoc"]
    opaque = report["protected-blob"]
    candidate = report["protected-blob-same-origin"]
    assert red["frame_became_parent_content"] and not red["fragment_kept_same_document"]
    assert opaque["fragment_kept_same_document"] and not opaque["fragment_in_url"] and not opaque["browser_scrolled_to_target"]
    assert candidate == {
        "sandbox": "allow-same-origin", "authored_script_ran": False, "fragment_kept_same_document": True,
        "retained_utf8_target": True, "browser_scrolled_to_target": True, "frame_protocol": "blob",
        "fragment_in_url": True, "frame_became_parent_content": False, "blob_revoked": True,
    }
    assert report["ordinary-srcdoc"] == {"sandbox": "allow-scripts", "authored_script_ran": True}
    return report


def main():
    with ThreadingHTTPServer(("127.0.0.1", 0), AppPage) as server:
        service = Thread(target=server.serve_forever, daemon=True)
        service.start()
        try:
            report = asyncio.run(measure(f"http://127.0.0.1:{server.server_port}"))
        finally:
            server.shutdown()
            service.join()
    encoded = json.dumps(report, indent=2) + "\n"
    Path(sys.argv[1]).write_text(encoded)
    print(encoded, end="")


if __name__ == "__main__":
    main()
