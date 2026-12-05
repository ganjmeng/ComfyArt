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

raise SystemExit(pytest.main(sys.argv[1:]))
