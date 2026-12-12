"""Use installed Google Chrome when Playwright's bundled Chromium is absent."""
from playwright.async_api import BrowserType

_orig = BrowserType.launch

async def _launch(self, *args, **kwargs):
    kwargs.setdefault("executable_path", "/usr/bin/google-chrome")
    return await _orig(self, *args, **kwargs)

BrowserType.launch = _launch
