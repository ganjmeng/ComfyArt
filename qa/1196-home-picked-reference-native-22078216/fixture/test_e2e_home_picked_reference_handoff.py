"""Verify Home picked-Agent references and legacy incoming links on committed dist."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from PIL import Image
import pytest

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401

pw = pytest.importorskip("playwright.async_api")
SKILL = "yingzao"
BRIEF = "Prepare my selected references before any generation."
ROLE = "Use this as the composition reference."
MEDIA = '.tl-shape[data-shape-type="image"], .tl-shape[data-shape-type="video"]'
FILES = (("home-layout.png", "#102744"), ("home-style.png", "#ab643a"))


def _file(name, color):
    buffer = io.BytesIO()
    Image.new("RGB", (61, 79), color).save(buffer, "PNG")
    return {"name": name, "mimeType": "image/png", "buffer": buffer.getvalue()}


async def _check_original(page, app_url, url, digest):
    original = await page.request.get(urljoin(app_url, url))
    assert original.ok
    assert hashlib.sha256(await original.body()).hexdigest() == digest


async def test_home_pick_preserves_references_without_reupload_and_old_link_stays_composer_only(
    app_url, mock_ws, fake_provider
):
    assert (Path(__file__).resolve().parents[1] / "dist/index.html").is_file()
    write_settings(**{"bot-provider": fake_provider.id, "enable-bot": True, "enable-mcp": True})
    files = [_file(*entry) for entry in FILES]
    expected_digests = [hashlib.sha256(file["buffer"]).hexdigest() for file in files]
    posts = []
    evidence_dir = os.environ.get("COMFYART_MARKETPLACE_REFERENCE_SHOTS")

    def uploads():
        return [path for path in posts if path == "/api/upload/image"]

    def sends():
        return [path for path in posts if path.endswith("/send")]

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900}, service_workers="block"
        )
        origin = urlsplit(app_url).netloc
        await context.route(
            "**/*",
            lambda route: route.continue_()
            if urlsplit(route.request.url).netloc == origin
            else route.abort(),
        )
        page = await context.new_page()
        await page.add_init_script(
            "localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')"
        )
        page.on(
            "request",
            lambda request: posts.append(urlsplit(request.url).path)
            if request.method == "POST"
            else None,
        )
        try:
            await page.goto(app_url)
            home = page.get_by_test_id("home-box")
            await pw.expect(home.locator(".ca-landing__mode[data-agent]")).to_be_visible()
            await page.get_by_test_id("home-plus").click()
            await page.get_by_test_id("home-plus-skills").click()
            await page.locator(f'[data-testid="home-skill-row"][data-skill="{SKILL}"]').click()
            await pw.expect(page.get_by_test_id("home-skill-chip")).to_be_visible()
            await pw.expect(page.get_by_test_id("skill-run-dialog")).to_have_count(0)
            await home.locator('input[type="file"][accept="image/*"]').set_input_files(files)
            await pw.expect(home.locator(".ca-landing__ref img")).to_have_count(2)
            assert len(uploads()) == 2 and not sends()
            home_draft = home.locator(".ca-landing__input")
            await home_draft.fill(BRIEF)
            await home_draft.press("Enter")
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            draft = page.locator(".ca-composer__input")
            await pw.expect(page.get_by_test_id("composer-skill-chip")).to_be_visible()
            await pw.expect(draft).to_have_value(BRIEF)

            shelf = page.get_by_test_id("project-references")
            await pw.expect(shelf).to_be_visible()
            cards = shelf.get_by_test_id("project-reference-card")
            await pw.expect(cards).to_have_count(2)
            refs = []
            for index, (name, _) in enumerate(FILES):
                card = cards.filter(has_text=name)
                await pw.expect(card.get_by_test_id("project-reference-draft-position")).to_have_text(str(index + 1))
                note = card.get_by_test_id("project-reference-note")
                await pw.expect(note).to_have_text("Add a note")
                thumb = await card.locator("img").get_attribute("src")
                assert thumb
                await _check_original(page, app_url, thumb, expected_digests[index])
                refs.append(thumb)
            assert len(uploads()) == 2 and not sends()
            assert await page.locator(MEDIA).count() == 0

            first = cards.filter(has_text=FILES[0][0])
            async with page.expect_response(
                lambda response: response.request.method == "PUT" and "/projects/" in response.url
            ):
                await first.get_by_test_id("project-reference-note").click()
                await first.get_by_test_id("project-reference-note-input").fill(ROLE)
                await first.get_by_test_id("project-reference-note-input").press("Enter")
            await page.reload(wait_until="domcontentloaded")
            await pw.expect(draft).to_have_value(BRIEF)
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            if not await shelf.is_visible():
                await page.get_by_test_id("project-reference-toggle").click()
            await pw.expect(cards).to_have_count(2)
            await pw.expect(first.get_by_test_id("project-reference-note")).to_have_text(ROLE)
            assert len(uploads()) == 2 and not sends()
            assert await page.locator(MEDIA).count() == 0
            if evidence_dir:
                await page.screenshot(
                    path=Path(evidence_dir) / "home-picked-project-references.png",
                    mask=[page.get_by_test_id("ws-balance")], animations="disabled",
                )

            async with page.expect_request(lambda request: request.method == "POST" and request.url.endswith("/send")) as sent:
                await draft.press("Enter")
            payload = (await sent.value).post_data_json
            assert [ref["id"] for ref in payload["refs"]] == ["loose:0", "loose:1"]
            assert [ref.get("notes", "") for ref in payload["refs"]] == [ROLE, ""]
            for ref, digest in zip(payload["refs"], expected_digests, strict=True):
                await _check_original(page, app_url, ref["src"], digest)
            assert len(uploads()) == 2 and len(sends()) == 1

            # Reuse these exact application uploads through the old incoming URL shape in a separate project.
            old = urlencode({
                "project": "p1196directlegacy", "new": "1", "skill": SKILL,
                "mode": "agent", "ask": "Old incoming reference draft", "ref": refs,
            }, doseq=True)
            await page.goto(f"{app_url}?{old}")
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            await pw.expect(draft).to_have_value("Old incoming reference draft")
            chips = page.locator('[data-testid="composer-capsule"][data-loose]')
            for reloads in range(3):
                await pw.expect(chips.get_by_test_id("user-ref-chip")).to_have_text(["image-1", "image-2"])
                if not await shelf.is_visible():
                    await page.get_by_test_id("project-reference-toggle").click()
                await pw.expect(shelf).to_be_visible()
                await pw.expect(cards).to_have_count(0)
                assert await page.locator(MEDIA).count() == 0
                assert len(uploads()) == 2 and len(sends()) == 1
                if reloads < 2:
                    await page.reload(wait_until="domcontentloaded")
                    await pw.expect(draft).to_have_value("Old incoming reference draft")
                    await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            assert "ref" not in parse_qs(urlsplit(page.url).query)
            assert mock_ws["quotes"] == [] and mock_ws["submits"] == []
            if evidence_dir:
                path = Path(evidence_dir)
                await page.screenshot(
                    path=path / "legacy-project-after-two-refreshes.png",
                    mask=[page.get_by_test_id("ws-balance")], animations="disabled",
                )
                receipt = {
                    "original_byte_sha256_in_draft_order": expected_digests,
                    "local_upload_count": len(uploads()),
                    "local_chat_send_count": len(sends()),
                    "sent_reference_ids": [ref["id"] for ref in payload["refs"]],
                    "sent_reference_notes": [ref.get("notes", "") for ref in payload["refs"]],
                    "home_project_reloads": 1,
                    "legacy_project_reloads": 2,
                    "legacy_project_drawer_entries": 0,
                    "legacy_project_additional_uploads_or_sends": 0,
                    "supplier_quotes": len(mock_ws["quotes"]),
                    "supplier_jobs": len(mock_ws["submits"]),
                }
                (path / "home-picked-reference-receipt.json").write_text(
                    json.dumps(receipt, indent=2) + "\n"
                )
        finally:
            await browser.close()
