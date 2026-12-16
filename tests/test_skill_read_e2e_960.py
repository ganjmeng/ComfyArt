"""Read errors must survive the browser command bus without echoing tool inputs."""

import re
from urllib.parse import urljoin

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


async def test_skill_read_recovery_hints_reach_mcp(app_url, mock_ws, ws_forward):
    write_settings(**{"enable-mcp": True})
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(service_workers="block")
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.goto(app_url + "?project=skill-read&new=1")
            await page.wait_for_function("() => Boolean(window.__caEditor)")
            project, _ = await _bind_open_project(page)

            async def failure(**args):
                response = await page.request.post(urljoin(app_url, f"/api/comfyart/mcp?project={project}"), data={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "skill", "arguments": {"action": "read", **args}},
                })
                result = (await response.json())["result"]
                assert result["isError"]
                return result["content"][0]["text"]

            marker = "[non-retryable]"
            assert marker in await failure(id="")
            assert marker in await failure(id="   ")
            bad = "untrusted-" + marker
            for text, action in [(await failure(id=bad), "list"),
                                 (await failure(id="youtube-channel-banner", path=bad), "resources")]:
                assert f'action="{action}"' in text
                assert marker not in text and "untrusted" not in text
            # A storage failure is not a lookup miss. Never forward a raw exception.
            await page.route("**/api/userdata?dir=*", lambda route: route.fulfill(status=503, body=bad))
            unexpected = await failure(id="youtube-channel-banner")
            assert all(part not in unexpected for part in (marker, "untrusted", "503", "comfyart/skills", 'action="'))
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
