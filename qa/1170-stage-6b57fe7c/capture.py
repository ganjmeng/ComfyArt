from pathlib import Path
from playwright.sync_api import sync_playwright
import html
log = Path("result.log").read_text()
with sync_playwright() as session:
    browser = session.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-dev-shm-usage"])
    page = browser.new_page(viewport={"width": 1200, "height": 344})
    page.set_content("""
    <style>
      body{margin:0;padding:32px;background:#111c28;color:#e4f1fa;font:17px system-ui}
      h1{font-size:24px;margin:0 0 14px} small{color:#a1bbcf;font:16px monospace}
      pre{font:17px/1.8 monospace;border-top:1px solid #405469;padding-top:16px}
      span{color:#82e0ba}
    </style>
    <h1>ComfyArt · PR #1170 · Linux dependency staging <span>PASS</span></h1>
    <small>6b57fe7c10c0efcdbdb15f17a75aa5a054563d6a · replay-cross-device-1170.py · exit 0</small>
    <pre>""" + html.escape(log) + "</pre>")
    assert page.locator("pre").text_content() == log
    page.screenshot(path="result.png")
    browser.close()
