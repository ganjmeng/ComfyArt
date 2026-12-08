"""#748 e2e (mock only, $0): media[]-driven left renderer → 当前模板 wiring (click only, hover doesn't change it),
template-class Start disabled look, and video media actually plays. QA748_SHOTS=/dir writes L/R-ready shots."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from skill_media_fixture import (
    FRAME_TRANSITION_URL, MOTION_MEDIA, POSTER_MOTION_URL, capture_skill_media, route_skill_media,
)
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401  (fixtures)

pw = pytest.importorskip("playwright.async_api")
ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not any((ROOT / "dist").glob("*")), reason="needs built dist/")
SHOTS = os.environ.get("QA748_SHOTS")


async def _open(p, app_url, sid, lang, theme):  # noqa: F811
    browser = await p.chromium.launch()
    pg = await (await browser.new_context(viewport={"width": 1440, "height": 900})).new_page()
    await pg.add_init_script(f"localStorage.setItem('comfyart.lang','{lang}');localStorage.setItem('comfyart.theme','{theme}')")
    if sid == "motion-poster-generator":
        await route_skill_media(pg, MOTION_MEDIA)
    await pg.goto(app_url)
    await pg.get_by_test_id("rail-skills").click()
    await pg.get_by_test_id("skills-wall").wait_for()
    card = pg.locator(f'[data-testid="skills-wall"] [data-testid="skills-wall-card"][data-skill="{sid}"]')
    await card.scroll_into_view_if_needed()
    await card.hover()
    await card.get_by_test_id("skills-card-try").click()
    if sid == "motion-poster-generator":
        # #1125 plaza Try is composer chip + brief. #806 cover, featured, and both template
        # videos stay on the skill; this click does not open SkillRunDialog.
        chip = pg.get_by_test_id("composer-skill-chip")
        await chip.wait_for(timeout=20000)
        want = "动态海报" if lang == "zh" else "Motion Poster"
        assert want in await chip.inner_text(), (lang, await chip.inner_text())
        await pg.locator(".ca-composer__input").wait_for(timeout=10000)
        assert await pg.get_by_test_id("skill-run-dialog").count() == 0
        return browser, pg, None
    if sid == "packaging-design-director":
        # #1047 plaza Try is composer chip + brief. Home 精选 packaging cards have no data-preset,
        # so the real collection-looking click also goes to composer and does not open SkillRunDialog.
        from tests.packaging_plaza_e2e import assert_plaza_composer, click_packaging_featured_goes_to_composer
        await assert_plaza_composer(pg, sid, lang)
        await click_packaging_featured_goes_to_composer(pg, sid, lang)
        return browser, pg, None
    dlg = pg.locator(f'[data-testid="skill-run-dialog"][data-skill="{sid}"]')
    await dlg.wait_for(timeout=10000)
    return browser, pg, dlg


def _shot(name):
    Path(SHOTS).mkdir(parents=True, exist_ok=True)
    return str(Path(SHOTS) / name)


@pytest.mark.parametrize("lang,theme", [("zh", "light"), ("en", "light"), ("zh", "dark"), ("en", "dark")])
@pytest.mark.parametrize("sid", ["packaging-design-director", "motion-poster-generator"])
async def test_skillrun_748(app_url, sid, lang, theme):  # noqa: F811
    async with pw.async_playwright() as p:
        browser, pg, dlg = await _open(p, app_url, sid, lang, theme)
        if sid in ("packaging-design-director", "motion-poster-generator"):
            # Real plaza Try never opens the template dialog, so there is
            # no 当前模板 / tile / Start wiring to click. Do not fiber-open it.
            assert dlg is None
            assert await pg.get_by_test_id("skill-run-dialog").count() == 0
            assert await pg.evaluate("localStorage.getItem('comfyart.skillTemplateUsage')") in (None, "{}")
            if SHOTS:
                await pg.screenshot(path=_shot(f"748-{sid}-{lang}-{theme}.png"))
            await browser.close()
            return
        go = dlg.get_by_test_id("skill-run-go")
        assert await go.get_attribute("aria-disabled") == "true", sid  # template-class: required empty → disabled look
        tiles = dlg.get_by_test_id("skill-run-preset")
        assert await tiles.count() == 2
        MEDIA = "els => els.map(t => [...t.querySelectorAll('.ca-skillrun__presetimg > img, .ca-skillrun__presetimg > video, .ca-skillrun__presetimg > [data-pending-wash]')].map(e => e.getAttribute('src') || 'pending'))"
        before = await tiles.evaluate_all(MEDIA)
        name0 = await dlg.get_by_test_id("skill-run-current-name").inner_text()
        await tiles.nth(1).hover()
        await pg.wait_for_timeout(400)
        assert await dlg.get_by_test_id("skill-run-current-name").inner_text() == name0  # hover never changes 当前模板
        if SHOTS:
            await pg.screenshot(path=_shot(f"748-{sid}-{lang}-{theme}-hover.png"))
        await tiles.nth(1).click()
        want = await tiles.nth(1).locator(".ca-skillrun__presetname").inner_text()
        assert await tiles.evaluate_all(MEDIA) == before, sid  # #751 HOLD: each card keeps its OWN cover; selection never reassigns media
        assert await dlg.get_by_test_id("skill-run-current-name").inner_text() == want  # click drives name
        cur = dlg.get_by_test_id("skill-run-current-thumb")
        if not await tiles.nth(1).locator(".ca-skillrun__presetimg > img").count():  # #751 HOLD: unwashed slot → unified placeholder, no fake image
            assert await cur.locator("img").count() == 0 and await cur.locator("[data-pending-wash]").count() == 1
        else:
            thumb = await cur.locator("img").get_attribute("src")
            tile_img = await tiles.nth(1).locator(".ca-skillrun__presetimg > img").get_attribute("src")
            assert thumb == tile_img
        # #748: 首尾帧动画 adds its own start_frame upload.
        assert await dlg.locator("#skill-run-start_frame").count() == 1
        await tiles.nth(0).click()
        assert await dlg.locator("#skill-run-start_frame").count() == 0
        await tiles.nth(1).click()
        assert await dlg.get_by_test_id("skill-run-current-usage").count() == 0  # usedCount 0 ⇒ usage line hidden
        assert await dlg.get_by_test_id("skill-run-meta").get_attribute("data-used") == "0"  # follows the selected template
        await pg.mouse.move(5, 5)
        for index, (url, width, height) in enumerate(((POSTER_MOTION_URL, 1112, 834), (FRAME_TRANSITION_URL, 720, 1280))):
            tile = tiles.nth(index)
            video = tile.get_by_test_id("skill-run-preset-video")
            assert await video.get_attribute("src") == url
            await tile.hover()
            await pg.wait_for_function("v => !v.paused && v.currentTime > 0", arg=await video.element_handle(), timeout=5000)
            assert await video.evaluate("v => [v.videoWidth, v.videoHeight]") == [width, height]
            await capture_skill_media(tile, f"748-motion-{index + 1}-{lang}-{theme}")
        await pg.wait_for_timeout(500)
        if SHOTS:
            await pg.screenshot(path=_shot(f"748-{sid}-{lang}-{theme}.png"))
        await browser.close()


async def test_used_count_plus_one_on_successful_start_748(app_url):  # noqa: F811
    """#1047: plaza Try and home 精选 do not open SkillRunDialog, so there is no template Start
    that can record `packaging-design-director/<preset>` usage. Assert the real clicks do not
    write that key. Do not fiber-open the dialog to click Start."""
    async with pw.async_playwright() as p:
        browser, pg, dlg = await _open(p, app_url, "packaging-design-director", "zh", "light")
        assert dlg is None
        used = await pg.evaluate("localStorage.getItem('comfyart.skillTemplateUsage')")
        assert used in (None, "{}")
        assert "packaging-design-director/" not in (used or "")
        await browser.close()
