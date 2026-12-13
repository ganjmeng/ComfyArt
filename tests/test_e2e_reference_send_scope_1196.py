"""Delayed uploads and failed sends stay within their original Reference draft scope."""
import asyncio
import os
from pathlib import Path
from urllib.parse import urljoin

import pytest

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_e2e_project_reference_order_1196 import _image

pw = pytest.importorskip("playwright.async_api")
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "dist/index.html").is_file(), reason="needs built dist/")


@pytest.mark.parametrize("existing", [True, False], ids=["switch-chat", "first-send"])
async def test_failed_send_preserves_draft_origin(app_url, mock_ws, fake_provider, monkeypatch, existing):
    from ComfyArt.api import bot

    monkeypatch.setattr(bot, "list_providers", lambda: [fake_provider])
    write_settings(**{"bot-provider": fake_provider.id, "enable-bot": True, "enable-mcp": True})
    project = "failed-reference-send"
    prompt = "Keep A's words and image."
    another = "Keep B's independent draft."
    name = "original-reference.png"
    url = f"{app_url}?project={project}"
    chats_url = urljoin(app_url, "/api/comfyart/bot/chats")
    started, finish = asyncio.Event(), asyncio.Event()
    send_paths = []
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={"width": 1440, "height": 900})
        await page.add_init_script("localStorage.setItem('comfyart.lang','en')")

        async def reject_send(route):
            assert route.request.post_data_json["skill_id"] == "motion-poster-generator"
            send_paths.append(route.request.url)
            started.set()
            await asyncio.wait_for(finish.wait(), 15)
            await route.fulfill(status=503, json={"error": "Test failure for original send"})

        await page.route("**/bot/chats/*/send", reject_send)
        composer = page.locator(".ca-composer__input")
        shelf = page.get_by_test_id("project-references")
        card = shelf.get_by_test_id("project-reference-card").filter(has_text=name)
        draft = page.locator('[data-testid="composer-capsule"][data-loose]')

        async def open_chat(title):
            await page.get_by_title("Chat History", exact=True).click()
            await page.locator(".ca-history__item").get_by_text(title, exact=True).click()

        try:
            ids = {}
            if existing:
                for title in ("Original chat A", "Other chat B"):
                    created = await page.request.post(chats_url, data={"project": project, "title": title, "provider": fake_provider.id})
                    assert created.ok
                    ids[title] = (await created.json())["chat"]["id"]
            await page.goto(url + "&new=1")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.get_by_test_id("project-reference-toggle").click()
            await shelf.get_by_test_id("project-reference-file").set_input_files(_image(name, "#76858e"))
            await pw.expect(card).to_be_visible()
            for _ in range(80):
                saved = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
                if saved.ok and name in await saved.text():
                    break
                await asyncio.sleep(0.15)
            else:
                raise AssertionError("Prepared reference did not reach the saved project")
            if existing:
                await open_chat("Other chat B")
                await card.get_by_test_id("project-reference-attach").click()
                await composer.fill(another)
                await open_chat("Original chat A")
                await pw.expect(composer).to_have_value("")

                # A batch started in A still prepares project cards in order, without editing B.
                uploading, resume = asyncio.Event(), asyncio.Event()

                async def delay_upload(route):
                    uploading.set()
                    await asyncio.wait_for(resume.wait(), 12)
                    await route.continue_()

                await page.route("**/upload/image*", delay_upload, times=1)
                await page.locator('.ca-composer input[type="file"]').set_input_files([
                    _image("first.png", "#824b33"), _image("second.png", "#547e86"),
                ])
                await asyncio.wait_for(uploading.wait(), 10)
                try:
                    await open_chat("Other chat B")
                    await pw.expect(composer).to_have_value(another)
                finally:
                    resume.set()
                await pw.expect(shelf.locator(".ca-project-refs__name")).to_have_text(["second.png", "first.png", name])
                await pw.expect(draft).to_have_count(1)
                await pw.expect(draft).to_have_attribute("title", name)
                await pw.expect(composer).to_have_value(another)
                await open_chat("Original chat A")
                await pw.expect(draft).to_have_count(0)
                await pw.expect(composer).to_have_value("")
            await card.get_by_test_id("project-reference-attach").click()
            await composer.fill("/Motion")
            await page.get_by_test_id("slash-menu").locator('[data-skill="motion-poster-generator"]').click()
            chip = page.get_by_test_id("composer-skill-chip")
            await pw.expect(chip).to_contain_text("Motion Poster")
            await composer.fill(prompt)
            if existing:
                await open_chat("Other chat B")
                await pw.expect(composer).to_have_value(another)
                await pw.expect(chip).to_have_count(0)
                await open_chat("Original chat A")
                await pw.expect(composer).to_have_value(prompt)
                await pw.expect(chip).to_contain_text("Motion Poster")
            await pw.expect(page.locator('button[data-slot="send"]')).to_be_enabled(timeout=12000)
            await composer.press("Enter")
            await asyncio.wait_for(started.wait(), 10)
            if existing:
                await open_chat("Other chat B")
                await pw.expect(composer).to_have_value(another)
                assert send_paths[0].endswith(f"/{ids['Original chat A']}/send")
            async with page.expect_response(lambda response: response.status == 503 and response.url.endswith("/send")):
                finish.set()
            await pw.expect(page.get_by_text("This generation didn't finish.", exact=False).first).to_be_visible()
            if existing:
                await pw.expect(composer).to_have_value(another)
                await open_chat("Original chat A")
            else:
                await page.reload(wait_until="domcontentloaded")
                await page.locator(".lm-loader").wait_for(state="hidden")
            await pw.expect(composer).to_have_value(prompt)
            await pw.expect(chip).to_contain_text("Motion Poster")
            await pw.expect(draft).to_have_attribute("title", name)
            if output := os.environ.get("COMFYART_REFERENCE_ORDER_SHOTS"):
                label = "switched-chat" if existing else "first-send"
                await page.screenshot(path=Path(output) / f"failed-reference-{label}.png", animations="disabled")
            assert len(send_paths) == 1
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            finish.set()
            await browser.close()
