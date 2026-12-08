"""Verify the shared input bundle in ComfyArt without starting a provider turn."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from urllib.parse import quote, urljoin, urlsplit
from zipfile import ZipFile

from playwright.async_api import async_playwright, expect

from loopback_fixture import local_app, mock_ws
from test_e2e_create_entry_650 import _listing

PACKAGE = Path(__file__).with_name("shared-anchor-hero.zip")
SOURCE = Path(os.environ["SONA_PAID"])
OUT = Path(os.environ["PACKAGING_QA_OUT"])
SKILL_ID = "shared-anchor-hero"
NAME = "Shared-anchor website hero"


async def test_bundle_and_reference_are_preserved(local_app, mock_ws):
    with ZipFile(PACKAGE) as archive:
        original_case = archive.read(f"{SKILL_ID}/case.json")
    case = json.loads(original_case)
    assert sha256(SOURCE.read_bytes()).hexdigest() == case["reference"]["sha256"]

    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900}, locale="zh-CN", service_workers="block",
        )
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        await page.route("**/api/userdata?dir=*", _listing)
        try:
            await page.goto(local_app)
            await page.get_by_test_id("rail-skills").click()
            await page.get_by_test_id("skills-create-menu").click()
            await page.get_by_test_id("skills-import").click()
            await page.get_by_test_id("skill-import-zip-input").set_input_files(str(PACKAGE))
            await page.get_by_test_id("skill-import-dialog").wait_for(state="detached")
            assert not await page.get_by_test_id("skill-import-error").count()
            await page.keyboard.press("Escape")
            card = page.get_by_test_id("skills-group-yours").locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL_ID}"]')
            await card.get_by_role("heading", name=NAME).click()
            await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(NAME)
            key = quote(f"comfyart/skills/{SKILL_ID}/files/case.json", safe="")
            sidecar = await page.request.get(urljoin(local_app, f"/api/comfyart/userdata/{key}"))
            assert sidecar.ok and await sidecar.body() == original_case
            await page.locator(".lm-loader").wait_for(state="detached")
            await page.locator(".ca-dock input[type=file][accept*=image]").set_input_files(str(SOURCE))
            await page.wait_for_function(r"""() => window.__caEditor?.getCurrentPageShapes().some(s =>
                s.type === 'image' && /\/view[?]/.test(window.__caEditor.getAsset(s.props.assetId)?.props.src || ''))""")
            original = await page.evaluate("""() => {
                const e = window.__caEditor;
                const shape = e.getCurrentPageShapes().find(s => s.type === 'image');
                const asset = e.getAsset(shape.props.assetId);
                return {url: asset.props.src, width: asset.props.w, height: asset.props.h};
            }""")
            assert [original["width"], original["height"]] == case["reference"]["dimensions"]
            source_url = urljoin(page.url, original["url"])
            assert urlsplit(source_url).hostname == "127.0.0.1"
            response = await page.request.get(source_url)
            assert response.ok and sha256(await response.body()).hexdigest() == case["reference"]["sha256"]
            composer = page.locator(".ca-composer__input")
            await composer.fill(case["prompt"])
            await expect(composer).to_have_value(case["prompt"])
            await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(NAME)
            await expect(page.get_by_test_id("user-ref-chip")).to_have_text("image-1")
            await composer.evaluate("(field) => { field.scrollTop = 0 }")
            await page.screenshot(path=OUT / "comfyart-ready.jpg", type="jpeg", quality=91)
            assert not mock_ws["wire"] and not mock_ws["submits"] and not mock_ws["uploads"]
            (OUT / "import-receipt.json").write_text(json.dumps({
                "skill_id": SKILL_ID,
                "zip_sha256": sha256(PACKAGE.read_bytes()).hexdigest(),
                "stored_case_sha256": sha256(original_case).hexdigest(),
                "reference_sha256": case["reference"]["sha256"],
                "reference_dimensions": case["reference"]["dimensions"],
                "composer_reference_chip_verified": True,
                "composer_prepared": True,
                "provider_calls": 0,
                "new_supplier_cost_usd": 0,
            }, indent=2) + "\n")
        finally:
            await browser.close()
