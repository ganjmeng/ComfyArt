"""Check the production harness can mount its local Chromium home."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401


async def test_local_frontend_mount(app_url):
    events = []
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        page.on("pageerror", lambda exc: events.append(["pageerror", str(exc), getattr(exc, "stack", None)]))
        page.on("console", lambda event: events.append(["console", event.text]) if event.type == "error" else None)
        page.on("response", lambda response: events.append(["http", response.status, urlsplit(response.url).path])
                if response.status >= 400 else None)
        await page.goto(app_url)
        try:
            await page.get_by_test_id("rail-skills").wait_for(timeout=3500)
        finally:
            detail = {
                "title": await page.title(), "body": (await page.locator("body").inner_text())[:260],
                "scripts": await page.locator("script[src]").evaluate_all("nodes => nodes.map(n => n.getAttribute('src'))"),
                "events": events,
            }
            dest = Path(os.environ["EXPLICIT_QUOTE_OUT"]).parent
            (dest / "frontend-load.json").write_text(json.dumps(detail, indent=2) + "\n")
        await browser.close()
