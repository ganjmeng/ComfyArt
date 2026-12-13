"""Marketplace form uploads enter the project reference shelf, with no provider activity."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

from PIL import Image
import pytest

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401

pw = pytest.importorskip("playwright.async_api")
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "dist/index.html").is_file(), reason="needs built dist/")
SKILL = "motion-poster-generator"
FIELDS = (
    ("source_image", "final.png", "Source artwork (final frame)", "#102744"),
    ("start_frame", "first.png", "First-frame image (optional)", "#ab643a"),
)
UPDATED = "Use this exact image as the held final frame."


async def test_marketplace_role_order_survives_project_and_draft_restore(app_url, mock_ws, fake_provider, monkeypatch):
    from ComfyArt.api import bot

    # This replay uses the registered local fixture provider. Discovery of installed agents is separate.
    monkeypatch.setattr(bot, "list_providers", lambda: [fake_provider])
    write_settings(**{"bot-provider": fake_provider.id, "enable-bot": True, "enable-mcp": True})
    raw = {}
    for key, name, _role, color in FIELDS:
        buffer = io.BytesIO()
        Image.new("RGB", (63, 81), color).save(buffer, "PNG")
        raw[key] = {"name":name, "mimeType":"image/png", "buffer":buffer.getvalue()}
    digests = [hashlib.sha256(raw[key]["buffer"]).hexdigest() for key, *_ in FIELDS]
    posts = []
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
        origin = urlsplit(app_url).netloc
        await context.route("**/*", lambda route: route.continue_()
                            if urlsplit(route.request.url).netloc == origin else route.abort())
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
        page.on("request", lambda r: posts.append(r) if r.method == "POST" else None)
        try:
            await page.goto(app_url)
            await page.get_by_test_id("rail-skills").click()
            card = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await card.scroll_into_view_if_needed()
            await card.hover()
            await card.get_by_role("button", name="Templates", exact=True).click()
            dialog = page.get_by_test_id("skill-run-dialog")
            await dialog.locator('[data-testid="skill-run-preset"][data-preset="t2"]').click()
            # Upload in the opposite order to the declared form roles.
            for key, *_ in reversed(FIELDS):
                field = dialog.locator(f'[data-testid="skill-run-field"][data-key="{key}"]')
                await field.locator('input[type="file"]').set_input_files(raw[key])
                await pw.expect(field.locator(".ca-gen__ref img")).to_be_visible()
            await dialog.get_by_test_id("skill-run-go").click()
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            composer = page.locator(".ca-composer__input")
            await pw.expect(page.get_by_test_id("composer-skill-chip")).to_be_visible()
            draft = page.locator('[data-testid="composer-capsule"][data-loose]')
            await pw.expect(draft.get_by_test_id("user-ref-chip")).to_have_text(["image-1", "image-2"])
            shelf = page.get_by_test_id("project-references")
            shots = os.environ.get("COMFYART_MARKETPLACE_REFERENCE_SHOTS")
            if shots:
                await page.screenshot(path=Path(shots)/"marketplace-project-entry.png", animations="disabled",
                                      mask=[page.get_by_test_id("ws-balance")])
            await pw.expect(shelf).to_be_visible(timeout=3500)
            cards = shelf.get_by_test_id("project-reference-card")
            await pw.expect(cards).to_have_count(2)
            canvas_media = page.locator('.tl-shape[data-shape-type="image"], .tl-shape[data-shape-type="video"]')
            assert await canvas_media.count() == 0
            for index, (_key, name, role, _color) in enumerate(FIELDS):
                await pw.expect(draft.nth(index)).to_have_attribute("title", f"skill-{SKILL}-{name}")
                ref = cards.filter(has_text=name)
                await pw.expect(ref.get_by_test_id("project-reference-note")).to_have_text(role)
                await pw.expect(ref.get_by_test_id("project-reference-draft-position")).to_have_text(str(index + 1))
                thumb = await ref.locator("img").get_attribute("src")
                assert thumb
                response = await page.request.get(urljoin(app_url, thumb))
                assert response.ok and hashlib.sha256(await response.body()).hexdigest() == digests[index]
            assert len([post for post in posts if urlsplit(post.url).path == "/api/upload/image"]) == 2
            assert not [post for post in posts if urlsplit(post.url).path.endswith(("/send", "/wavespeed/run"))]

            first = cards.filter(has_text="final.png")
            async with page.expect_response(lambda r: r.request.method == "PUT" and "/projects/" in r.url):
                await first.get_by_test_id("project-reference-note").click()
                await first.get_by_test_id("project-reference-note-input").fill(UPDATED)
                await first.get_by_test_id("project-reference-note-input").press("Enter")
            project = parse_qs(urlsplit(page.url).query)["project"][0]
            await page.wait_for_function(
                """async ([url, note]) => {
                  const response = await fetch(url);
                  return response.ok && (await response.text()).includes(note);
                }""",
                arg=[urljoin(app_url, f"/api/comfyart/projects/{project}"), UPDATED],
            )
            await page.reload(wait_until="domcontentloaded")
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            await pw.expect(draft.get_by_test_id("user-ref-chip")).to_have_text(["image-1","image-2"])
            if not await shelf.is_visible():
                await page.get_by_test_id("project-reference-toggle").click()
            await pw.expect(first.get_by_test_id("project-reference-note")).to_have_text(UPDATED)
            assert await canvas_media.count() == 0
            if shots:
                await page.screenshot(path=Path(shots)/"marketplace-reference-drawer.png", animations="disabled",
                                      mask=[page.get_by_test_id("ws-balance")])
            await pw.expect(page.locator('button[data-slot="send"]')).to_be_enabled(timeout=12000)
            async with page.expect_request(lambda r: r.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            payload = (await sent.value).post_data_json
            assert [row["id"] for row in payload["refs"]] == ["loose:0","loose:1"]
            assert [row["notes"] for row in payload["refs"]] == [UPDATED, FIELDS[1][2]]
            for row, digest in zip(payload["refs"], digests, strict=True):
                response = await page.request.get(urljoin(app_url, row["src"]))
                assert response.ok and hashlib.sha256(await response.body()).hexdigest() == digest
            assert len([post for post in posts if urlsplit(post.url).path == "/api/upload/image"]) == 2
            assert mock_ws["submits"] == [] and mock_ws["quotes"] == []
            if shots:
                evidence = {
                    "source": "marketplace motion-poster-generator / real skill form / template t2",
                    "upload_order": ["first.png", "final.png"], "draft_order": ["final.png", "first.png"],
                    "reference_ids": [row["id"] for row in payload["refs"]],
                    "reference_roles_at_send": [row["notes"] for row in payload["refs"]],
                    "original_digests_in_draft_order": digests,
                    "native_local_uploads": 2, "project_reloads": 1, "local_chat_sends": 1,
                    "auto_sends": 0, "supplier_quotes": 0, "supplier_submissions": 0, "spend_usd": 0,
                }
                (Path(shots)/"marketplace-reference-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
        finally:
            await browser.close()
