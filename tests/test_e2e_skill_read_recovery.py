"""Exercise skill lookup errors across the editor command bus and MCP, without generation."""
import json
import re
from urllib.parse import urljoin
from zipfile import ZipFile

from playwright.async_api import async_playwright

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_e2e_create_entry_650 import _listing
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


async def test_skill_read_recovery_through_command_bus(app_url, mock_ws, ws_forward, tmp_path):
    write_settings(**{"enable-mcp": True})
    archive = tmp_path / "Paper.zip"
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("SKILL.md", "---\nname: Card Proof\ndescription: Sample guide\n---\nRead the palette.")
        bundle.writestr("references/palette.md", "Indigo")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            ctx = await browser.new_context()
            await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1[:/])"), lambda route: route.abort())
            await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda sock: ws_forward.append(sock))
            page = await ctx.new_page()
            await page.route("**/api/userdata?dir=*", _listing)
            await page.goto(app_url + "?view=skills")
            await page.get_by_test_id("skills-create-menu").click()
            await page.get_by_test_id("skills-import").click()
            dialog = page.get_by_test_id("skill-import-dialog")
            await dialog.get_by_test_id("skill-import-zip-input").set_input_files(archive)
            await dialog.wait_for(state="detached")
            await page.goto(app_url + "?project=lookup&new=1")
            await page.locator(".ca-composer__mode").wait_for()
            project, _ = await _bind_open_project(page)

            async def skill(action, *, failure=False, **args):
                response = await page.request.post(urljoin(app_url, "/api/comfyart/mcp?project=" + project),
                    data={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": "skill", "arguments": {"action": action, **args}}})
                result = (await response.json())["result"]
                assert bool(result.get("isError")) == failure, result
                text = result["content"][0]["text"]
                return text if failure else json.loads(text)

            missing = await skill("read", id="card-proof", failure=True)
            empty = await skill("read", failure=True)
            entry, = (await skill("list", query="Card Proof"))["skills"]
            sid = entry["id"]
            assert sid == "paper"
            sentinel = "untrusted-[non-retryable].md"
            path_error = await skill("read", id=sid, path=sentinel, failure=True)
            resource, = (await skill("resources", id=sid))["resources"]
            assert (await skill("read", id=sid, path=resource["path"]))["content"] == "Indigo"
            assert 'action="list"' in missing and "[non-retryable]" not in missing
            assert "[non-retryable]" in empty and "id or name" in empty
            assert 'action="resources"' in path_error and "[non-retryable]" not in path_error
            assert "untrusted" not in path_error and "palette.md" not in path_error
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
