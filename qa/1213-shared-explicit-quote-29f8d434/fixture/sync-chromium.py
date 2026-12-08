"""Run the bundled-CSS card checks with local Chromium and a loopback asset server."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import unquote, urlsplit

import pytest
from playwright.sync_api import BrowserType, Page

launch = BrowserType.launch
navigate = Page.goto
servers = {}


class QuietAssets(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def guess_type(self, path):
        media_type = super().guess_type(path)
        if media_type == "text/html":
            return "text/html; charset=utf-8"
        return media_type


def system_chromium(browser_type, **kwargs):
    kwargs.pop("channel", None)
    return launch(browser_type, executable_path=os.environ["POSTER_CHROMIUM"], **kwargs)


def serve_local_test_file(page, url, **kwargs):
    address = urlsplit(url)
    if address.scheme == "file":
        file = Path(unquote(address.path))
        if file.parent not in servers:
            handler = partial(QuietAssets, directory=file.parent)
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            Thread(target=server.serve_forever, daemon=True).start()
            servers[file.parent] = server
        _, port = servers[file.parent].server_address
        url = f"http://127.0.0.1:{port}/{file.name}?{address.query}"
    return navigate(page, url, **kwargs)


BrowserType.launch = system_chromium
Page.goto = serve_local_test_file
try:
    result = pytest.main(sys.argv[1:])
finally:
    for server in servers.values():
        server.shutdown()
        server.server_close()
raise SystemExit(result)
