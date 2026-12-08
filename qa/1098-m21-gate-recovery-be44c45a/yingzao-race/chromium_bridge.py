"""Run source-baseline Playwright cases with the installed system Chromium."""
import os

from playwright.async_api import BrowserType

_launch = BrowserType.launch

async def launch(self, *args, **kwargs):
    kwargs.setdefault("executable_path", os.environ["NOTICE_CHROMIUM"])
    return await _launch(self, *args, **kwargs)

BrowserType.launch = launch
