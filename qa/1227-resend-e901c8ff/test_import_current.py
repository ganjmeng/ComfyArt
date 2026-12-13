"""Offline Chromium regressions for import formats and same-origin publication."""
import asyncio
from io import BytesIO
import json
import os
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from playwright.async_api import BrowserType, async_playwright, expect
import pytest

from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_e2e_create_entry_650 import (
    _listing,
    test_import_skill_from_dropdown_end_to_end_650 as existing_import_test,
)

OUT = Path(os.environ["SHOTS_650"])
NAME = "Concurrent Gallery QA"
SLUG = "concurrent-gallery-qa"
LOCK = "comfyart-personal-skill-creation"


@pytest.fixture(autouse=True)
def native_browser(monkeypatch):
    launch = BrowserType.launch

    async def chromium(self, **kwargs):
        return await launch(self, executable_path="/usr/bin/chromium", **kwargs)

    monkeypatch.setattr(BrowserType, "launch", chromium)


@pytest.mark.parametrize("lang", ["zh", "en"])
@pytest.mark.parametrize("file_name", ["poster-650.zip", "SKILL.md"])
async def test_import_format(app_url, lang, tmp_path, file_name, monkeypatch):  # noqa: F811
    import test_e2e_create_entry_650 as upstream

    target = OUT / lang
    target.mkdir(exist_ok=True)
    monkeypatch.setattr(upstream, "SHOTS", str(target))
    await existing_import_test(app_url, lang, tmp_path, file_name)


def definition(instructions):
    return f"---\nname: {NAME}\ndescription: Chromium import fixture\n---\n\n{instructions}\n"


def package():
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(f"{SLUG}/SKILL.md", definition("Use the editorial layout."))
        archive.writestr(f"{SLUG}/layout.json", '{"title":"Editorial pack"}')
    return {"name": f"{SLUG}.zip", "mimeType": "application/zip", "buffer": stream.getvalue()}


async def open_import(page, url):
    await page.route("**/api/userdata?dir=*", _listing)
    await page.goto(f"{url.rstrip('/')}/?view=skills")
    await page.get_by_test_id("skills-create-menu").click()
    await page.get_by_test_id("skills-import").click()
    return page.get_by_test_id("skill-import-zip-input")


def relative_path(url):
    path = unquote(urlsplit(url).path).split("/api/userdata/", 1)[-1]
    return path.removeprefix("comfyart/skills/")


async def test_concurrent_name_zip_and_markdown(app_url):  # noqa: F811
    import folder_paths

    first_resource = asyncio.Event()
    release = asyncio.Event()
    writes = []
    async with async_playwright() as browser_api:
        browser = await browser_api.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900})
        try:
            await context.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url).hostname == "127.0.0.1" else route.abort())
            await context.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")

            async def watch_write(route):
                path = relative_path(route.request.url)
                if route.request.method == "POST" and path.startswith(SLUG):
                    writes.append(path)
                    if path == f"{SLUG}/files/layout.json":
                        first_resource.set()
                        await asyncio.wait_for(release.wait(), 15)
                await route.continue_()

            await context.route("**/api/userdata/**", watch_write)
            first, second = await context.new_page(), await context.new_page()
            first_input, second_input = await asyncio.gather(
                open_import(first, app_url), open_import(second, app_url)
            )
            await first_input.set_input_files(package())
            await asyncio.wait_for(first_resource.wait(), 10)
            await second_input.set_input_files({
                "name": "SKILL.md",
                "mimeType": "text/markdown",
                "buffer": definition("Use the mobile layout.").encode(),
            })
            await second.wait_for_function(
                "async (name) => (await navigator.locks.query()).pending.some(lock => lock.name === name)",
                arg=LOCK,
            )
            snapshot = await second.evaluate("() => navigator.locks.query()")
            assert any(lock["name"] == LOCK for lock in snapshot["held"])
            assert not any(path.endswith("/SKILL.md") for path in writes)
            directory = Path(folder_paths.STATE["base"]) / "user/default/comfyart/skills"
            assert not (directory / SLUG / "SKILL.md").exists()
            release.set()
            for page in (first, second):
                await page.get_by_test_id("skill-import-dialog").wait_for(state="detached", timeout=15000)
                assert not await page.get_by_test_id("skill-import-error").count()

            expected_ids = [SLUG, SLUG + "-2"]
            assert sorted(path.name for path in directory.glob(f"{SLUG}*")) == expected_ids
            first_md = (directory / SLUG / "SKILL.md").read_text()
            second_md = (directory / (SLUG + "-2") / "SKILL.md").read_text()
            assert NAME in first_md and "Use the editorial layout." in first_md
            assert NAME in second_md and "Use the mobile layout." in second_md
            assert json.loads((directory / SLUG / "files/layout.json").read_text()) == {"title": "Editorial pack"}
            assert not (directory / (SLUG + "-2") / "files/layout.json").exists()
            assert writes.index(f"{SLUG}/files/layout.json") < writes.index(f"{SLUG}/SKILL.md")
            assert writes.index(f"{SLUG}/SKILL.md") < writes.index(f"{SLUG}-2/SKILL.md")
            await second.goto(f"{app_url.rstrip('/')}/?view=skills")
            await second.get_by_role("tab", name="Personal").click()
            cards = second.get_by_test_id("skills-group-yours")
            for skill_id in expected_ids:
                await expect(cards.locator(f'[data-testid="skills-wall-card"][data-skill="{skill_id}"]').get_by_role("heading", name=NAME)).to_be_visible()
            await second.screenshot(path=OUT / "concurrent-same-name-personal.png", animations="disabled")
            (OUT / "concurrency.json").write_text(json.dumps({
                "browser": browser.version,
                "web_locks_during_contention": snapshot,
                "writes_in_order": writes,
                "personal_card_ids": expected_ids,
                "zip_resource": "Editorial pack",
                "standalone_markdown": "Use the mobile layout.",
                "real_model_requests": 0,
            }, indent=2))
        finally:
            release.set()
            await browser.close()
