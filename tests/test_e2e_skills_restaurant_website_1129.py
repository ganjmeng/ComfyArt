"""#1129 (#911 #40) e2e: restaurant-website plaza Try opens the composer, not SkillRunDialog. $0 mock."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401

pw = pytest.importorskip("playwright.async_api")
ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not any((ROOT / "dist").glob("*")), reason="needs built dist/")


async def test_restaurant_website_plaza_opens_composer(app_url):  # noqa: F811
    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        pg = await (await browser.new_context(viewport={"width": 1280, "height": 800})).new_page()
        await pg.add_init_script(
            "localStorage.setItem('comfyart.lang','zh');"
            "localStorage.setItem('comfyart.theme','light');"
            "localStorage.setItem('comfyart.rail.collapsed','0');"
        )
        await pg.goto(app_url + "?view=skills")
        card = pg.locator('[data-testid="skills-wall-card"][data-skill="restaurant-website"]')
        await card.scroll_into_view_if_needed()
        await card.click()
        await pg.wait_for_url(re.compile(r"[?&]skill=restaurant-website"), timeout=10_000)
        assert "new=1" in pg.url
        assert await pg.get_by_test_id("skill-run-dialog").count() == 0
        chip = pg.get_by_test_id("composer-skill-chip")
        await chip.wait_for(timeout=15_000)
        assert "餐厅网站创建器" in await chip.inner_text()
        await pg.locator(".ca-composer__input").wait_for(timeout=10_000)
        await browser.close()
