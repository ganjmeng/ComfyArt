"""Run real Chromium in the gate's offline test configuration."""
import sys
from urllib.parse import urlsplit

sys.path.insert(0, "tests")
sys.path.append("/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages")
from playwright.async_api import Browser, BrowserType

original_launch = BrowserType.launch
original_new_context = Browser.new_context


async def launch(browser_type, **kwargs):
    return await original_launch(browser_type, executable_path="/usr/bin/chromium", **kwargs)


async def local_only(route):
    url = urlsplit(route.request.url)
    if url.scheme not in {"http", "https"} or url.hostname in {"localhost", "127.0.0.1", "::1"}:
        await route.continue_()
    else:
        await route.abort()


async def new_context(browser, **kwargs):
    context = await original_new_context(browser, **kwargs)
    await context.route("**/*", local_only)
    return context


BrowserType.launch = launch
Browser.new_context = new_context
import pytest

from pathlib import Path
import asyncio
import json
import subprocess

from aiohttp import web


class FailureUi:
    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        page = item.funcargs["page"]
        patch = item.funcargs["monkeypatch"]
        mock = item.funcargs["mock_ws"]
        target = item.module.EDIT
        original_json = web.json_response
        actual_provider_errors = []
        tasks = []

        def reject_only_model_submit(data, *args, **kwargs):
            item_data = data.get("data", {}) if isinstance(data, dict) else {}
            last_model = mock["submits"][-1][0] if mock["submits"] else None
            if (isinstance(item_data, dict) and item_data.get("status") == "created"
                    and "requested" in item_data and last_model == target):
                error = {"code": 5000, "message": "Controlled local provider failure"}
                actual_provider_errors.append({
                    "path": f"/api/v3/{target}", "status": 500,
                    "request": mock["submits"][-1][1], "response": error,
                })
                return original_json(error, status=500)
            return original_json(data, *args, **kwargs)

        patch.setattr(web, "json_response", reject_only_model_submit)

        async def capture(response):
            return {"path": urlsplit(response.url).path, "status": response.status,
                    "request": response.request.post_data_json, "response": await response.json()}

        def on_response(response):
            if response.request.method == "POST" and response.url.endswith("/comfyart/wavespeed/run"):
                tasks.append(asyncio.create_task(capture(response)))

        loop = page._impl_obj._loop

        async def watch():
            page.on("response", on_response)

        loop.run_until_complete(watch())
        outcome = yield
        if outcome.excinfo:
            return
        assert len(actual_provider_errors) == 1

        async def save_artifacts():
            responses = await asyncio.gather(*tasks)
            rejected = [r for r in responses if r["status"] == 502]
            assert len(rejected) == 1 and rejected[0]["response"]["error"]["kind"] == "failed"
            expected_text = item.module.ZH["wsErr.failed"]
            assert expected_text in await page.locator("body").inner_text()
            status_ui = page.get_by_text(expected_text, exact=True).last
            if await status_ui.is_visible():
                await status_ui.screenshot(path=str(item.module.SHOTS / "actual-502-ui-crop.png"))
            evidence = {
                "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                "provider_mock_http": actual_provider_errors,
                "browser_actual_run_http": rejected[0],
                "browser_visible_message": expected_text,
                "canvas_image_count": await item.module._images(page),
            }
            (item.module.SHOTS / "actual-502-ui.json").write_text(
                json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
            )

        loop.run_until_complete(save_artifacts())


raise SystemExit(pytest.main(
    ["-q", "-s", "tests/test_e2e_comment_edit.py::test_comment_edit_provider_failure_is_reported"],
    plugins=[FailureUi()],
))
