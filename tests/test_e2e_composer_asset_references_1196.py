"""A library image chosen for chat attaches the stored original without a canvas placement."""

import hashlib
import io
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import pytest
from PIL import Image

from test_a_class_fullapp_e2e_911 import local_agent  # noqa: F401
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401


PURPOSE = "Use the original image as the subject reference."
COPY_PURPOSE = "Use the portrait only as a reference for pencil texture."


def _fixture_images():
    archive = os.environ.get("COMFYART_COMPOSER_ASSET_ORIGINALS")
    if archive:
        originals = [Path(name) for name in archive.split(os.pathsep)]
        assert len(originals) == 2
        return [(name, file.read_bytes()) for name, file in zip(
            ("subject-portrait.png", "crayon-result.png"), originals, strict=True)]
    values = []
    for name, color in (("subject-portrait.png", "#5a7158"), ("crayon-result.png", "#d69254")):
        data = io.BytesIO()
        Image.new("RGB", (96, 128), color).save(data, format="PNG")
        values.append((name, data.getvalue()))
    return values


def _hex(data):
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("width,role_copy", [(1440, False), (390, False), (1440, True), (390, True)],
                         ids=["1440", "390", "1440-purpose", "390-purpose"])
async def test_selecting_library_images_attaches_existing_originals_without_canvas_objects(
    app_url, mock_ws, local_agent, width, role_copy,
):
    originals = _fixture_images()
    pictures = []
    suffix = f"{width}-purpose" if role_copy else str(width)
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(viewport={"width": width, "height": 900 if width > 400 else 844},
                                                has_touch=width < 400, service_workers="block")
            origin = urlsplit(app_url).netloc
            await context.route("**/*", lambda route: route.continue_()
                                if urlsplit(route.request.url).netloc == origin else route.abort())
            page = await context.new_page()
            page.set_default_timeout(10000)
            await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
            posts = []
            page.on("request", lambda request: posts.append(urlsplit(request.url).path)
                    if request.method == "POST" else None)
            for label, data in originals:
                response = await page.request.post(
                    urljoin(app_url, "/api/upload/image"),
                    multipart={"image": {"name": label, "mimeType": "image/png", "buffer": data},
                               "subfolder": "comfyart", "type": "input"},
                )
                assert response.ok
                result = await response.json()
                original = "/api/view?" + urlencode({
                    "filename": result["name"], "subfolder": result["subfolder"], "type": result["type"],
                })
                # The asset grid uses a preview URL. Chat should resolve the full saved asset.
                preview = "/api/view?preview=webp&" + urlencode({
                    "type": result["type"], "subfolder": result["subfolder"], "filename": result["name"],
                })
                pictures.append({"name": label, "original": original, "preview": preview})

            async def assets(route):
                q = parse_qs(urlsplit(route.request.url).query).get("name_contains", [""])[0]
                await route.fulfill(json={"assets": [
                    {"id": item["name"], "name": item["name"], "mime_type": "image/png", "preview_url": item["preview"]}
                    for item in pictures if q.casefold() in item["name"].casefold()
                ], "next_cursor": None})

            await page.route("**/api/assets?**", assets)
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.locator(".tl-canvas").wait_for(state="attached")
            composer = page.locator(".ca-composer")
            draft = composer.locator(".ca-composer__input")
            images = page.locator('.tl-shape[data-shape-type="image"]')
            loose = composer.locator('[data-testid="composer-capsule"][data-loose]')
            shelf = page.get_by_test_id("project-references")
            cards = shelf.get_by_test_id("project-reference-card")

            async def close_mobile_shelf():
                if width < 400 and await shelf.is_visible():
                    await page.locator(".ca-side[data-references] button[title=Close]").click()

            await draft.fill("@subject")
            await page.get_by_test_id("at-menu").locator('[data-at-group="assets"]').get_by_role(
                "button", name=pictures[0]["name"], exact=True,
            ).click()
            await pw.expect(loose).to_have_count(1, timeout=2400)
            await pw.expect(images).to_have_count(0)

            await composer.locator('.ca-composer__foot button[title="Add"]').click()
            await page.get_by_role("button", name="Add Assets", exact=True).click()
            await page.locator(".ca-assets-pop").locator(f'button[title="{pictures[1]["name"]}"]').click()
            await pw.expect(loose.get_by_test_id("user-ref-chip")).to_have_text(["image-1", "image-2"])
            await pw.expect(images).to_have_count(0)
            assert posts.count("/api/upload/image") == 0
            assert not any(path.endswith("/send") for path in posts)
            if not await shelf.is_visible():
                if width < 641:
                    await composer.locator('.ca-composer__foot button[title="Add"]').click()
                    await page.get_by_test_id("composer-project-references").click()
                else:
                    await page.get_by_test_id("project-reference-toggle").click()
            await pw.expect(cards).to_have_count(2)
            await pw.expect(cards.filter(has_text=pictures[0]["name"]).get_by_test_id("project-reference-draft-position")).to_have_text("1")
            await pw.expect(cards.filter(has_text=pictures[1]["name"]).get_by_test_id("project-reference-draft-position")).to_have_text("2")
            note = cards.filter(has=page.get_by_text(pictures[0]["name"], exact=True))
            async with page.expect_response(
                lambda response: response.request.method == "PUT" and "/projects/" in response.url
            ) as written:
                await note.get_by_test_id("project-reference-note").click()
                await note.get_by_test_id("project-reference-note-input").fill(PURPOSE)
                await note.get_by_test_id("project-reference-note-input").press("Enter")
            assert (await written.value).ok
            await pw.expect(note.get_by_test_id("project-reference-note")).to_have_text(PURPOSE)
            expected_note = PURPOSE
            if role_copy:
                await note.get_by_test_id("project-reference-menu").click()
                await page.get_by_role("button", name="Duplicate", exact=True).click()
                copy_name = f"{pictures[0]['name']} copy"
                copy = cards.filter(has=page.get_by_text(copy_name, exact=True))
                await copy.get_by_test_id("project-reference-note").click()
                await copy.get_by_test_id("project-reference-note-input").fill(COPY_PURPOSE)
                await copy.get_by_test_id("project-reference-note-input").press("Enter")
                await copy.get_by_test_id("project-reference-attach").click()
                await pw.expect(loose.first).to_have_attribute("title", copy_name)
                await close_mobile_shelf()
                await draft.fill("@subject")
                await page.get_by_test_id("at-menu").locator('[data-at-group="assets"]').get_by_role(
                    "button", name=pictures[0]["name"], exact=True,
                ).click()
                await close_mobile_shelf()
                await composer.locator('.ca-composer__foot button[title="Add"]').click()
                await page.get_by_role("button", name="Add Assets", exact=True).click()
                await page.locator(".ca-assets-pop").locator(f'button[title="{pictures[0]["name"]}"]').click()
                expected_note = COPY_PURPOSE
            project = parse_qs(urlsplit(page.url).query)["project"][0]
            async def wait_for_saved_references():
                url = urljoin(app_url, f"/api/comfyart/projects/{project}")
                for _ in range(80):
                    saved = await page.request.get(url, headers={"Cache-Control": "no-cache"})
                    if saved.ok:
                        records = (await saved.json())["document"]["store"].values()
                        doc = next((item for item in records if item["typeName"] == "document"), {})
                        references = doc.get("meta", {}).get("references", [])
                        notes = {reference.get("notes") for reference in references}
                        if len(references) == (3 if role_copy else 2) and {PURPOSE, expected_note} <= notes:
                            return
                    await page.wait_for_timeout(100)
                pytest.fail("Project autosave did not persist the expected reference cards and purposes")

            await wait_for_saved_references()
            if shots := os.environ.get("COMFYART_COMPOSER_ASSET_SHOTS"):
                await page.screenshot(path=Path(shots) / f"library-references-{suffix}.png", animations="disabled")
            await close_mobile_shelf()
            await draft.fill("Keep the subject identity and the crayon palette.")
            await pw.expect(composer.locator('button[data-slot="send"]')).to_be_enabled()
            async with page.expect_response(lambda response: response.request.method == "POST"
                                            and response.url.endswith("/send")) as sent:
                await draft.press("Enter")
            sent_response = await sent.value
            assert sent_response.ok
            body = sent_response.request.post_data_json
            refs = body["refs"]
            assert [row["id"] for row in refs] == ["loose:0", "loose:1"]
            assert [row["src"] for row in refs] == [item["original"] for item in pictures]
            seen = []
            for payload in refs:
                saved = await page.request.get(urljoin(app_url, payload["src"]))
                assert saved.ok
                seen.append(_hex(await saved.body()))
            assert seen == [_hex(data) for _, data in originals]
            await wait_for_saved_references()
            await page.goto(f"{app_url}?{urlencode({'project': project})}")
            await page.locator(".tl-canvas").wait_for(state="attached")
            await page.locator(".lm-loader").wait_for(state="hidden")
            if not await shelf.is_visible():
                if width < 641:
                    await composer.locator('.ca-composer__foot button[title="Add"]').click()
                    await page.get_by_test_id("composer-project-references").click()
                else:
                    await page.get_by_test_id("project-reference-toggle").click()
            await pw.expect(cards).to_have_count(3 if role_copy else 2)
            await pw.expect(note.get_by_test_id("project-reference-note")).to_have_text(PURPOSE)
            if role_copy:
                await pw.expect(copy.get_by_test_id("project-reference-note")).to_have_text(COPY_PURPOSE)
            await cards.locator("img").evaluate_all("images => Promise.all(images.map(image => image.decode()))")
            if shots:
                await page.screenshot(path=Path(shots) / f"reopened-references-{suffix}.png", animations="disabled")
            await pw.expect(images).to_have_count(0)
            assert not mock_ws["quotes"] and not mock_ws["submits"]
            if shots:
                Path(shots, f"reference-receipt-{suffix}.json").write_text(json.dumps({
                    "original_png_sha256": seen, "request_refs": refs, "viewport_width": width,
                    "originals_from_archive": bool(os.environ.get("COMFYART_COMPOSER_ASSET_ORIGINALS")),
                    "reopened_reference_library_and_note": True, "canvas_references_after_reopen": 0,
                    "browser_asset_reuploads": 0, "supplier_submissions": 0,
                }, ensure_ascii=False, indent=2) + "\n")
            assert refs[0]["notes"] == expected_note
        finally:
            await browser.close()
