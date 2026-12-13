"""#1125 opt-in e2e: plaza Try for motion-poster-generator opens the composer chip,
not SkillRunDialog. No generation, no paid API.
Run: QA687_REAL_URL=http://127.0.0.1:8188/comfyart/ Skipped otherwise."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.async_api")
URL = os.environ.get("QA687_REAL_URL")
SHOTS = os.environ.get("QA687_SHOTS")
pytestmark = pytest.mark.skipif(not URL, reason="needs QA687_REAL_URL (app in front of a real ComfyUI)")


async def test_motion_plaza_try_opens_composer_1125():
    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        pg = await (await browser.new_context(viewport={"width": 1440, "height": 900})).new_page()
        await pg.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
        await pg.goto(URL)
        await pg.get_by_test_id("rail-skills").click()
        card = pg.locator('[data-testid="skills-wall"] [data-testid="skills-wall-card"][data-skill="motion-poster-generator"]')
        await card.scroll_into_view_if_needed()
        await card.hover()
        await card.get_by_test_id("skills-card-try").click()
        chip = pg.get_by_test_id("composer-skill-chip")
        await chip.wait_for(timeout=20000)
        assert "Motion Poster" in await chip.inner_text()
        assert await pg.get_by_test_id("skill-run-dialog").count() == 0
        if SHOTS:
            await pg.wait_for_timeout(1200)
            await pg.screenshot(path=str(Path(SHOTS) / "skill-fields-motion-plaza-composer-en-light.png"))
        await browser.close()
