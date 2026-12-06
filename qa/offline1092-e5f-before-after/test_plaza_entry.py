"""Capture the same Before & After Try entry on the baseline and candidate."""
import json
import os
import re
from urllib.parse import parse_qs, urlsplit
from pathlib import Path

from playwright.async_api import async_playwright

from test_e2e_comment_edit import app_url, mock_ws
from test_e2e_skill_cards_494 import _open


async def test_before_after_plaza_entry(app_url, mock_ws):
    expected = os.environ["ENTRY_KIND"]
    output = Path(os.environ["ENTRY_OUTPUT"])
    async with async_playwright() as playwright:
        browser, page = await _open(playwright, app_url, "zh", "light")
        # Baseline gallery renders the exact pinned image blobs from the local checkout.
        gallery_prefix = "https://raw.githubusercontent.com/ganjmeng/ComfyArt/15e9bdad271dc2cb0ac1a1c8621927c161ca9299/643/wash/before-after/"
        gallery = Path.cwd() / "643/wash/before-after"

        async def gallery_route(route):
            source = route.request.url
            try:
                proxied = parse_qs(urlsplit(source).query).get("url", [])
                if proxied:
                    source = proxied[0]
            except ValueError:
                await route.fallback()
                return
            name = source.removeprefix(gallery_prefix)
            if source.startswith(gallery_prefix) and re.fullmatch(r"cover\.webp|examples/0[1-8]\.webp", name):
                await route.fulfill(path=gallery / name, content_type="image/webp")
            else:
                await route.fallback()

        if expected == "dialog":
            await page.route(re.compile("before-after"), gallery_route)

        card = page.locator('[data-testid="skills-wall-card"][data-skill="before-after"]')
        await card.scroll_into_view_if_needed()
        await card.hover()
        await card.get_by_test_id("skills-card-try").click()
        dialog = page.locator('[data-testid="skill-run-dialog"][data-skill="before-after"]')
        if expected == "dialog":
            await dialog.wait_for(timeout=10000)
            assert await dialog.get_by_test_id("skill-run-meta").is_visible()
            await dialog.get_by_test_id("skill-run-example-stage").locator("img").evaluate(
                "async (img) => { await img.decode(); if (!img.naturalWidth) throw Error('No gallery pixels'); }"
            )
        else:
            chip = page.get_by_test_id("composer-skill-chip")
            await chip.wait_for(timeout=20000)
            assert "前后对比视觉" in await chip.inner_text()
            assert await dialog.count() == 0
        await page.screenshot(path=output / "plaza-entry.png", animations="disabled")
        assert mock_ws["submits"] == []
        snapshot = {"revision": os.environ["ENTRY_HEAD"], "dist": os.environ["ENTRY_DIST"],
                    "entry": expected, "viewport": page.viewport_size, "provider_stub_submissions": 0}
        (output / "plaza-entry.json").write_text(json.dumps(snapshot, indent=2)+"\n")
        await browser.close()
