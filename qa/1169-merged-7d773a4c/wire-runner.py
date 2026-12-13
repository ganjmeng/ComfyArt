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


class WireCapture:
    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        outcome = yield
        if not hasattr(item, "callspec") or not item.name.startswith("test_b_home_upscale"):
            return
        resolution = item.callspec.params["resolution"]
        source = item.callspec.params["source"]
        with Image.open(io.BytesIO(source)) as image:
            w, h = image.size
        edge = item.callspec.params["edge"]
        result = {
            "revision": os.environ["CAPTURE_REVISION"],
            "source_pixels": [w, h],
            "source_sha256": hashlib.sha256(source).hexdigest(),
            "selected_dimensions": [edge, edge * h // w],
            "selected_tier": resolution,
            "selected_long_edge": item.callspec.params["edge"],
            "actual_mock_http_posts": item.funcargs["mock_ws"]["submits"],
            "test_passed": outcome.excinfo is None,
        }
        output = Path(os.environ["TO3D_570_SHOTS"])
        output.mkdir(parents=True, exist_ok=True)
        (output / f"{resolution}-{w}x{h}-wire.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


raise SystemExit(pytest.main(sys.argv[1:], plugins=[WireCapture()]))
