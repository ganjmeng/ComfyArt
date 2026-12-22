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
