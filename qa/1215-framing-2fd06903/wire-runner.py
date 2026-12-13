import json
import io
import hashlib
from PIL import Image
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

import pytest
from playwright.async_api import Browser, BrowserType


original_launch = BrowserType.launch
original_context = Browser.new_context


async def launch(self, **kwargs):
    return await original_launch(self, executable_path="/usr/bin/chromium", **kwargs)


async def local_only(route):
    url = urlsplit(route.request.url)
    if url.scheme not in {"http", "https"} or url.hostname in {"localhost", "127.0.0.1", "::1"}:
        await route.continue_()
    else:
        await route.abort()


async def context(self, **kwargs):
    context = await original_context(self, **kwargs)
    await context.route("**/*", local_only)
    return context


BrowserType.launch = launch
Browser.new_context = context


raise SystemExit(pytest.main(sys.argv[1:]))
