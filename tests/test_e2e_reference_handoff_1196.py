"""Ordinary prepared-reference drafts survive empty or irrelevant entry handoffs."""
import asyncio
import os
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit

import pytest

from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_e2e_project_reference_order_1196 import _image

pw = pytest.importorskip("playwright.async_api")
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "dist/index.html").is_file(), reason="needs built dist/")


@pytest.mark.parametrize("entry", ["empty-marketplace", "irrelevant-query"])
async def test_ordinary_reference_restores_after_ineffective_handoff(app_url, mock_ws, entry):
    project = f"ordinary-reference-{entry}"
    project_page = f"{app_url}?{urlencode({'project': project})}"
    file_name = "prepared-portrait.png"
    prompt = "Keep the prepared portrait with this brief."
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
        origin = urlsplit(app_url).netloc
        await context.route("**/*", lambda route: route.continue_()
                            if urlsplit(route.request.url).netloc == origin else route.abort())
        page = await context.new_page()
        posts = []
        page.on("request", lambda request: posts.append(request.url) if request.method == "POST" else None)
        await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
        shelf = page.get_by_test_id("project-references")
        toggle = page.get_by_test_id("project-reference-toggle")
        card = shelf.get_by_test_id("project-reference-card").filter(has_text=file_name)
        composer = page.locator(".ca-composer__input")
        draft = page.locator('[data-testid="composer-capsule"][data-loose]')

        async def open_project(url):
            await page.goto(url, wait_until="domcontentloaded")
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)

        try:
            await open_project(project_page + "&new=1")
            await toggle.click()
            await shelf.get_by_test_id("project-reference-file").set_input_files(_image(file_name, "#526687"))
            await pw.expect(card).to_be_visible()
            for _ in range(80):
                saved = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
                if saved.ok and file_name in await saved.text():
                    break
                await asyncio.sleep(0.15)
            else:
                raise AssertionError("Prepared reference did not reach the project snapshot")

            if entry == "empty-marketplace":
                # An earlier build could remove an empty restore payload while leaving this active marker.
                await page.evaluate("project => sessionStorage.setItem('comfyart.skillLinkRestore.active.' + project, '1')", project)
                await open_project(project_page)
                if not await shelf.is_visible():
                    await toggle.click()
            await pw.expect(card).to_be_visible()
            await composer.fill("@")
            await page.get_by_test_id("at-menu").get_by_role("button", name=file_name, exact=True).click()
            await composer.fill(prompt)
            await pw.expect(draft).to_have_attribute("title", file_name)
            if entry == "irrelevant-query":
                await open_project(project_page + "&" + urlencode({"ask": " ", "tool": "unknown", "createSkill": "0"}))
                await pw.expect(draft).to_have_attribute("title", file_name)
                await pw.expect(composer).to_have_value(prompt)

            await open_project(project_page)
            await pw.expect(draft).to_have_attribute("title", file_name)
            await pw.expect(composer).to_have_value(prompt)
            if output := os.environ.get("COMFYART_REFERENCE_ORDER_SHOTS"):
                await page.screenshot(path=Path(output) / f"ordinary-reference-{entry}.png", animations="disabled")
            assert not [request for request in posts if urlsplit(request).path.endswith("/send")]
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
