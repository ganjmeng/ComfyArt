#!/usr/bin/env python3
"""Inspect one archived video in a 390×844 mobile-sized Chromium viewport."""

from argparse import ArgumentParser
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit
import json
import math
import re
import shutil

from playwright.sync_api import Error, sync_playwright


WIDTH = 390
HEIGHT = 844
HTML = """<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; media-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline' 'unsafe-eval'">
<style>
  html, body { margin: 0; background: #171412; }
  main { height: 100dvh; display: grid; place-items: center; }
  video { display: block; width: 100%; max-height: 100%; aspect-ratio: 3/4; object-fit: contain; }
</style>
<main><video muted loop playsinline preload="auto" src="motion.mp4" aria-label="桐灯"></video></main>
<script>
  const video = document.querySelector('video');
  const report = {wraps: [], callbacks: 0, last: null, waiting: 0};
  window.report = report;
  video.addEventListener('waiting', () => ++report.waiting);
  function observe(now, frame) {
    const point = {wallMs: now, mediaTime: frame.mediaTime, presentedFrames: frame.presentedFrames};
    if (report.last && report.last.mediaTime > video.duration - 0.5 && frame.mediaTime < 0.5) {
      report.wraps.push({before: report.last, after: point});
    }
    report.callbacks++;
    report.last = point;
    video.requestVideoFrameCallback(observe);
  }
  video.requestVideoFrameCallback(observe);
</script>
</html>
"""

GEOMETRY = """() => {
    const video = document.querySelector('video');
    const r = video.getBoundingClientRect();
    const style = getComputedStyle(video);
    return {
        viewport: [innerWidth, innerHeight], visualViewport: [visualViewport.width, visualViewport.height],
        screen: [screen.width, screen.height], devicePixelRatio,
        touchPoints: navigator.maxTouchPoints, documentWidth: document.documentElement.scrollWidth,
        cssMedia: {x: r.x, y: r.y, width: r.width, height: r.height, right: r.right, bottom: r.bottom,
                   objectFit: style.objectFit},
        nativePixels: [video.videoWidth, video.videoHeight], duration: video.duration,
        mediaOrigin: new URL(video.currentSrc).origin,
        loop: video.loop, muted: video.muted, inline: video.playsInline
    };
}"""


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


@contextmanager
def serve_archive(video):
    assets = {"/": ("text/html; charset=utf-8", HTML.encode("utf-8")),
              "/motion.mp4": ("video/mp4", video.read_bytes())}

    class ArchiveHandler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            if self.path not in assets:
                self.send_error(404)
                return
            content_type, body = assets[self.path]
            start, end = 0, len(body) - 1
            requested_range = self.headers.get("Range")
            if requested_range:
                byte_range = re.fullmatch(r"bytes=(\d+)-(\d*)", requested_range)
                if not byte_range or int(byte_range[1]) >= len(body):
                    self.send_error(416)
                    return
                start = int(byte_range[1])
                if byte_range[2]:
                    end = min(end, int(byte_range[2]))
            self.send_response(206 if requested_range else 200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            if requested_range:
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(body)}")
            self.end_headers()
            self.wfile.write(body[start:end + 1])

    with ThreadingHTTPServer(("127.0.0.1", 0), ArchiveHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def capture(page, output, filename):
    path = output / filename
    state = "() => ({time: document.querySelector('video').currentTime, frame: report.last})"
    before = page.evaluate(state)
    page.screenshot(path=path, timeout=5000)
    return {"file": filename, "sha256": digest(path), "before": before, "after": page.evaluate(state)}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chromium", default=shutil.which("chromium"))
    args = parser.parse_args()
    source = args.video.resolve(strict=True)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    blocked = []
    requests = []
    decode_errors = []
    with serve_archive(source) as origin, sync_playwright() as tools:
        browser = tools.chromium.launch(
            executable_path=args.chromium,
            args=["--disable-background-networking", "--disable-component-update", "--no-proxy-server"],
        )
        context = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            device_scale_factor=1, is_mobile=True, has_touch=True, service_workers="block",
        )

        def local_only(route):
            url = route.request.url
            if url in (origin + "/", origin + "/motion.mp4"):
                route.continue_()
            else:
                blocked.append(urlsplit(url).hostname)
                route.abort()

        context.route("**/*", local_only)
        page = context.new_page()
        page.on("request", lambda req: requests.append(req.url))
        page.on("pageerror", lambda error: decode_errors.append(str(error)))
        try:
            page.goto(origin + "/", wait_until="domcontentloaded")
        except Error as error:
            raise RuntimeError(f"Loopback navigation failed. Requests: {requests}. Blocked hosts: {blocked}.") from error
        video = page.locator("video")
        page.wait_for_function("document.querySelector('video').readyState >= 2", timeout=10000)
        geometry = page.evaluate(GEOMETRY)
        viewport = geometry["viewport"]
        box = geometry["cssMedia"]
        native_width, native_height = geometry["nativePixels"]
        assert viewport == [WIDTH, HEIGHT] and geometry["visualViewport"] == viewport, geometry
        assert geometry["documentWidth"] == WIDTH and box["x"] == 0 and box["right"] == WIDTH, geometry
        assert (box["width"], box["height"], box["y"], box["bottom"]) == (390, 520, 162, 682), geometry
        assert box["objectFit"] == "contain" and native_width * 4 == native_height * 3, geometry
        assert geometry["loop"] and geometry["muted"] and geometry["inline"], geometry
        assert geometry["mediaOrigin"] == origin and math.isclose(geometry["duration"], 6, abs_tol=0.1), geometry

        video.evaluate("video => video.play()")
        page.wait_for_function("report.last?.mediaTime >= 0.5", timeout=5000)
        shots = [capture(page, output, "mobile-early.png")]
        page.wait_for_function("report.last?.mediaTime >= 3", timeout=6000)
        shots.append(capture(page, output, "mobile-mid.png"))
        page.wait_for_function("report.wraps.length >= 2 && report.last?.mediaTime >= 0.5", timeout=16500)
        shots.append(capture(page, output, "mobile-after-second-wrap.png"))
        observed = page.evaluate("report")
        assert len(observed["wraps"]) >= 2 and not decode_errors and not blocked, observed
        assert set(requests) == {origin + "/", origin + "/motion.mp4"}, requests
        for wrap in observed["wraps"]:
            before, after = wrap["before"], wrap["after"]
            assert 0 < after["wallMs"] - before["wallMs"] < 500, wrap
            assert after["presentedFrames"] > before["presentedFrames"], wrap
        receipt = {
            "check": "archived video in an emulated mobile-sized viewport; no platform or native app",
            "source": str(source), "sourceSha256": digest(source), "browser": browser.version,
            "browserBinary": args.chromium, "geometry": geometry, "manualSeeks": 0,
            "playback": observed, "screenshots": shots, "pageRequests": requests,
            "externalRequestAttempts": blocked, "pageErrors": decode_errors,
        }
        (output / "mobile-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        browser.close()


if __name__ == "__main__":
    main()
