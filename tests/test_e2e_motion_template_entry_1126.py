"""Open the existing Motion Poster templates through the public skills wall."""

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401


pw = pytest.importorskip("playwright.async_api")
pytestmark = pytest.mark.skipif(not Path("dist/index.html").is_file(), reason="needs built dist/")
MEDIA = Path(os.environ.get("MOTION_TEMPLATE_MEDIA", Path(__file__).parent / "fixtures/skill_media"))
MOTION_ROOT = ("https://raw.githubusercontent.com/ganjmeng/ComfyArt/"
               "bd043d4cff5019fc4117b5b2f3a33ae437015a28/569/wash/motion/templates")
POSTER_MOTION_URL = f"{MOTION_ROOT}/01-poster-animation.mp4"
FRAME_TRANSITION_URL = f"{MOTION_ROOT}/02-first-to-last-frame-animation.mp4"
ASSETS = {
    POSTER_MOTION_URL: MEDIA / "poster-motion.mp4",
    FRAME_TRANSITION_URL: MEDIA / "frame-transition.mp4",
    f"{MOTION_ROOT}/01-poster-animation.webp": MEDIA / "poster-motion.webp",
    f"{MOTION_ROOT}/02-first-to-last-frame-animation.webp": MEDIA / "frame-transition.webp",
}
SKILL = "motion-poster-generator"


@pytest.mark.parametrize("lang,theme,name,templates", [
    ("zh", "light", "动态海报", "模板"),
    ("en", "dark", "Motion Poster", "Templates"),
])
async def test_default_composer_and_explicit_template_playback(app_url, mock_ws, lang, theme, name, templates):
    output = Path(os.environ["MOTION_TEMPLATE_OUT"]) if "MOTION_TEMPLATE_OUT" in os.environ else None
    has_media_fixtures = all(path.is_file() for path in ASSETS.values())
    if "MOTION_TEMPLATE_MEDIA" in os.environ:
        assert has_media_fixtures, "the requested template media set must be complete"
    origin = urlsplit(app_url).netloc
    generated_requests = []

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
        await context.route("**/*", lambda route: route.continue_()
                            if urlsplit(route.request.url).netloc == origin else route.abort())
        page = await context.new_page()
        page.on("request", lambda request: generated_requests.append(urlsplit(request.url).path)
                if request.method == "POST" and urlsplit(request.url).path.endswith(("/send", "/wavespeed/run", "/upload/image"))
                else None)
        if has_media_fixtures:
            from skill_media_fixture import route_skill_media
            await route_skill_media(page, ASSETS)
        await page.add_init_script(f"localStorage.setItem('comfyart.lang','{lang}');localStorage.setItem('comfyart.theme','{theme}')")
        try:
            await page.goto(app_url)
            rail = page.get_by_test_id("rail-skills")
            await rail.click()
            wall = page.get_by_test_id("skills-wall")
            card = wall.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await card.scroll_into_view_if_needed()
            await card.hover()
            await card.get_by_test_id("skills-card-try").click()
            await pw.expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(name)
            await pw.expect(page.get_by_test_id("skill-run-dialog")).to_have_count(0)
            assert not generated_requests

            await page.goto(app_url)
            await rail.click()
            await card.scroll_into_view_if_needed()
            await card.hover()
            if output:
                await card.screenshot(path=output / f"plaza-{lang}.png", animations="disabled")
            packaging = wall.locator('[data-testid="skills-wall-card"][data-skill="packaging-design-director"]')
            await pw.expect(packaging).to_have_count(1)
            await pw.expect(packaging.get_by_role("button", name=templates, exact=True)).to_have_count(0)
            entry = card.get_by_role("button", name=templates, exact=True)
            await pw.expect(entry).to_be_visible(timeout=4000)
            plaza_location = page.url
            await entry.focus()
            await entry.press("Enter")

            dialog = page.locator(f'[data-testid="skill-run-dialog"][data-skill="{SKILL}"]')
            await pw.expect(dialog).to_be_visible()
            assert page.url == plaza_location
            await pw.expect(page.get_by_test_id("composer-skill-chip")).to_have_count(0)
            tiles = dialog.get_by_test_id("skill-run-preset")
            await pw.expect(tiles).to_have_count(2)
            current = dialog.get_by_test_id("skill-run-current-name")
            await pw.expect(dialog.get_by_test_id("skill-run-go")).to_have_attribute("aria-disabled", "true")
            await pw.expect(dialog.locator("#skill-run-source_image")).to_have_count(1)
            details = []
            for preset, url, width, height, has_start_frame in (
                ("t1", POSTER_MOTION_URL, 1112, 834, False),
                ("t2", FRAME_TRANSITION_URL, 720, 1280, True),
            ):
                tile = dialog.locator(f'[data-testid="skill-run-preset"][data-preset="{preset}"]')
                name_before_hover = await current.inner_text()
                await tile.hover()
                video = tile.get_by_test_id("skill-run-preset-video")
                await pw.expect(video).to_have_attribute("src", url)
                if has_media_fixtures:
                    await page.wait_for_function("v => !v.paused && v.currentTime > 0", arg=await video.element_handle(), timeout=8000)
                    assert await video.evaluate("v => [v.videoWidth, v.videoHeight]") == [width, height]
                assert await current.inner_text() == name_before_hover
                await tile.click()
                await pw.expect(tile).to_have_attribute("aria-checked", "true")
                await pw.expect(current).to_have_text(await tile.locator(".ca-skillrun__presetname").inner_text())
                await pw.expect(dialog.locator("#skill-run-start_frame")).to_have_count(int(has_start_frame))
                if output:
                    await dialog.screenshot(path=output / f"{preset}-{lang}.png", animations="disabled")
                    details.append({"preset": preset, "url": url, "playback_verified": has_media_fixtures,
                                    "fixture_pixels": [width, height], "start_frame": has_start_frame})

            await dialog.get_by_test_id("skill-run-close").click()
            await pw.expect(dialog).to_have_count(0)
            assert page.url == plaza_location
            assert not generated_requests and not mock_ws["quotes"] and not mock_ws["submits"]
            if output:
                (output / f"receipt-{lang}.json").write_text(json.dumps({
                    "language": lang, "theme": theme, "default_try": "composer", "template_entry_used_keyboard": True,
                    "template_entry_kept_plaza_route": True, "packaging_control_has_no_template_entry": True,
                    "templates": details, "fixture_type": os.environ.get("MOTION_TEMPLATE_MEDIA_KIND", "synthetic_media_gate"),
                    "local_uploads": 0, "chat_sends": 0, "mock_supplier_quotes": 0, "mock_supplier_submits": 0,
                    "external_spend_usd": 0,
                }, indent=2) + "\n")
        finally:
            await browser.close()
