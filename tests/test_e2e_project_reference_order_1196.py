"""#1196 reference shelf position follows the current composer, independent of sort."""
from __future__ import annotations

import io
import os
from pathlib import Path

import pytest
from PIL import Image

from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401

pw = pytest.importorskip("playwright.async_api")
ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not (ROOT / "dist" / "index.html").is_file(), reason="needs built dist/")


def _image(name, color):
    output = io.BytesIO()
    Image.new("RGB", (72, 96), color).save(output, "PNG")
    return {"name": name, "mimeType": "image/png", "buffer": output.getvalue()}


@pytest.mark.parametrize(
    "lang, add, remove, position",
    [("en", "Add to Chat", "Remove from draft", "Draft attachment {}"),
     ("zh", "添加到对话", "从草稿移除", "草稿附件第 {} 项")],
)
async def test_reference_shelf_follows_draft_order(app_url, mock_ws, lang, add, remove, position):
    person, garment = "01-person.png", "02-garment.png"
    async with pw.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except pw.Error as exc:
            if "Executable doesn't exist" in str(exc):
                pytest.skip("Chromium not installed")
            raise
        context = await browser.new_context(viewport={"width": 1440, "height": 900})
        await context.route("**/*", lambda route: route.continue_()
                            if route.request.url.startswith(app_url.removesuffix("/comfyart/") + "/")
                            else route.abort())
        page = await context.new_page()
        await page.add_init_script(f"localStorage.setItem('comfyart.lang', '{lang}')")
        try:
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.locator(".tl-canvas").wait_for()
            await page.get_by_test_id("project-reference-toggle").click()
            shelf = page.get_by_test_id("project-references")
            await pw.expect(shelf).to_be_visible()
            cards = shelf.get_by_test_id("project-reference-card")
            names = cards.locator(".ca-project-refs__name")
            badges = cards.get_by_test_id("project-reference-draft-position")
            draft = page.locator('[data-testid="composer-capsule"][data-loose]')
            chips = draft.get_by_test_id("user-ref-chip")

            picker = shelf.get_by_test_id("project-reference-file")
            await picker.set_input_files(_image(person, "#465fae"))
            await pw.expect(names).to_have_text([person])
            await picker.set_input_files(_image(garment, "#de8457"))
            await pw.expect(names).to_have_text([garment, person])
            first = cards.filter(has_text=person).get_by_test_id("project-reference-attach")
            second = cards.filter(has_text=garment).get_by_test_id("project-reference-attach")
            await pw.expect(first).to_have_accessible_name(f"{add} · {person}")
            await pw.expect(second).to_have_accessible_name(f"{add} · {garment}")
            await pw.expect(badges).to_have_count(0)

            await first.click()
            await second.click()
            await pw.expect(chips).to_have_text(["image-1", "image-2"])
            await pw.expect(draft.nth(0)).to_have_attribute("title", person)
            await pw.expect(draft.nth(1)).to_have_attribute("title", garment)
            await pw.expect(first).to_have_attribute("aria-pressed", "true")
            await pw.expect(second).to_have_attribute("aria-pressed", "true")
            await pw.expect(badges).to_have_text(["2", "1"], timeout=1800)
            await pw.expect(first).to_have_accessible_name(f"{remove} · {person} · {position.format(1)}")
            await pw.expect(second).to_have_accessible_name(f"{remove} · {garment} · {position.format(2)}")
            if shot_dir := os.environ.get("COMFYART_REFERENCE_ORDER_SHOTS"):
                await shelf.screenshot(path=str(Path(shot_dir) / f"reference-order-{lang}.png"))

            await draft.nth(0).get_by_role("button").click()
            await pw.expect(first).to_have_attribute("aria-pressed", "false")
            await pw.expect(first).to_have_accessible_name(f"{add} · {person}")
            await pw.expect(first.get_by_test_id("project-reference-draft-position")).to_have_count(0)
            await pw.expect(second).to_have_accessible_name(f"{remove} · {garment} · {position.format(1)}")
            await pw.expect(chips).to_have_text(["image-1"])
            await first.click()
            await pw.expect(draft.nth(0)).to_have_attribute("title", garment)
            await pw.expect(draft.nth(1)).to_have_attribute("title", person)
            await pw.expect(chips).to_have_text(["image-1", "image-2"])
            await pw.expect(names).to_have_text([garment, person])
            await pw.expect(badges).to_have_text(["1", "2"])
            assert mock_ws["submits"] == []
        finally:
            await browser.close()
