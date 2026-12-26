"""An edited brief, its design rules and reference must reach the same saved skill."""
import asyncio
import json
from urllib.parse import unquote, urljoin, urlsplit

from test_e2e_comment_edit import SOURCE, app_url, mock_ws, pw, pytestmark  # noqa: F401
from test_e2e_create_entry_650 import _listing


async def test_save_waits_for_design_resources(app_url, fresh_user_dir):
    folder = fresh_user_dir / "user/default/comfyart/skills/brief-editor"
    folder.mkdir(parents=True)
    definition = folder / "SKILL.md"
    definition.write_text("---\nname: Studio brief\n---\n\nMake a poster.\n", encoding="utf-8")
    design = "Use blue on ivory. ![Print](reference.png)"
    revision = "Keep the paper border. Use the reference for colour only."
    started, release = asyncio.Event(), asyncio.Event()

    async def hold_upload(route):
        started.set()
        await release.wait()
        await route.continue_()

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(service_workers="block")
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            await page.route("**/api/userdata?dir=*", _listing)
            await page.route("**/api/upload/image", hold_upload)
            await page.goto(app_url + "?view=skills")
            await page.get_by_test_id("skills-search").click()
            row = page.locator(".ca-skills-dialog .ca-memory__row").filter(has_text="Studio brief")
            await row.get_by_title("Edit", exact=True).click()
            form = page.get_by_test_id("skill-form")
            save = form.locator(".ca-skillform__foot .ca-panel__primary")
            await form.get_by_title("Code", exact=True).click()
            await page.evaluate("""() => {
                const read = File.prototype.text
                File.prototype.text = async function () {
                    if (this.name === 'DESIGN.md') await new Promise(done => window.resumeRead = done)
                    return read.call(this)
                }
            }""")
            await form.locator('input[accept*=".md"]').set_input_files(
                {"name": "DESIGN.md", "mimeType": "text/markdown", "buffer": design.encode()})
            await form.locator('input[accept="image/*"]').set_input_files(
                {"name": "reference.png", "mimeType": "image/png", "buffer": SOURCE})
            await asyncio.wait_for(started.wait(), timeout=10)
            editor = form.get_by_test_id("skill-instructions").locator("textarea")
            await editor.fill(revision)
            await page.evaluate("window.resumeRead()")
            await pw.expect(form.locator('option[value="DESIGN.md"]')).to_have_count(1)
            assert await save.is_disabled()
            assert await editor.input_value() == revision
            release.set()
            await pw.expect(save).to_be_enabled()
            async with page.expect_response(lambda r: r.request.method == "POST" and
                    unquote(urlsplit(r.url).path).endswith("/brief-editor/files/DESIGN.md")) as saved:
                await save.click()
            assert (await saved.value).ok
            assert definition.read_text(encoding="utf-8").strip().endswith(revision)
            assert (folder / "files/DESIGN.md").read_text(encoding="utf-8") == design
            src = json.loads((folder / "images.json").read_text())["reference.png"]
            assert src.startswith("/api/view?")
            assert await (await page.request.get(urljoin(app_url, src))).body() == SOURCE
        finally:
            release.set()
            await browser.close()


async def test_edit_in_chat_saves_changed_personal_skill_before_navigation(app_url, fresh_user_dir):
    skill_id = "text-handoff-1690"
    folder = fresh_user_dir / "user/default/comfyart/skills" / skill_id
    design_file = folder / "files/DESIGN.md"
    design_file.parent.mkdir(parents=True)
    definition = folder / "SKILL.md"
    definition.write_text("---\nname: Text handoff sample\n---\n\nSummarize a paragraph.\n", encoding="utf-8")
    design_file.write_text("Use short sentences.", encoding="utf-8")
    revision = "Use short sentences and preserve quoted text."
    description = "A revised text summary skill."
    started, release = asyncio.Event(), asyncio.Event()
    handoffs = asyncio.Queue()
    writes = []

    async def observe(route):
        request = route.request
        if request.is_navigation_request():
            snapshot = (request.url, definition.read_text(encoding="utf-8"), design_file.read_text(encoding="utf-8"))
            await route.fulfill(status=204)  # Keep the project bootstrap and its first chat turn from running.
            handoffs.put_nowait(snapshot)
            return
        if request.method != "GET":
            path = unquote(urlsplit(request.url).path)
            writes.append(path)
            if request.method == "POST" and path.endswith("/files/DESIGN.md"):
                started.set()
                await release.wait()
        await route.fallback()

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(service_workers="block")
            await page.add_init_script("localStorage.setItem('comfyart.lang','en')")
            await page.route("**/api/userdata?dir=*", _listing)
            await page.route(lambda url: "?project=" in url or f"/{skill_id}/" in unquote(urlsplit(url).path), observe)
            for changed in (False, True):
                await page.goto(app_url + "?view=skills")
                await page.get_by_test_id("skills-search").click()
                row = page.locator(".ca-skills-dialog .ca-memory__row").filter(has_text="Text handoff sample")
                await row.get_by_title("Edit", exact=True).click()
                form = page.get_by_test_id("skill-form")
                edit = form.get_by_test_id("skill-edit-in-chat")
                await pw.expect(edit).to_have_text("Edit in Chat")
                if changed:
                    await form.get_by_title("Code", exact=True).click()
                    files = form.get_by_test_id("skill-instructions")
                    await files.locator("select").select_option("DESIGN.md")
                    await files.locator("textarea").fill(revision)
                    await pw.expect(edit).to_have_text("Save and edit in chat")
                    await form.get_by_test_id("skill-description").fill(description)
                await edit.click()
                if changed:
                    await asyncio.wait_for(started.wait(), timeout=10)
                    assert handoffs.empty()
                    release.set()
                url, saved_definition, saved_design = await asyncio.wait_for(handoffs.get(), timeout=10)
                assert f"editSkill={skill_id}" in urlsplit(url).query.split("&")
                if changed:
                    assert description in saved_definition
                    assert saved_design == revision
                else:
                    assert not writes
        finally:
            release.set()
            await browser.close()
