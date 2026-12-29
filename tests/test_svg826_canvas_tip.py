"""#826: three product-canvas states from local admit() fixtures. No vendor request.

The page is the real Tldraw canvas, ImageToolbar, and generator card.
The banner only labels the harness. Screenshots are LOCAL FIXTURE evidence.
"""
import hashlib
import importlib.util
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "tests" / "js" / "svg826"
pw = pytest.importorskip("playwright.sync_api")


def _raster():
    spec = importlib.util.spec_from_file_location("svg_raster", ROOT / "api" / "svg_raster.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["svg_raster"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def fixture_page(tmp_path_factory):
    public = tmp_path_factory.mktemp("svg826-public")
    raster = _raster()
    fix = ROOT / "tests" / "fixtures" / "svg826"
    path = raster.admit((fix / "path.svg").read_bytes())
    failed = raster.admit((fix / "text_only.svg").read_bytes())
    rejected = raster.admit((fix / "script.svg").read_bytes())
    assert path.status == "transparent" and path.preview_png
    assert failed.status == "preview_failed" and failed.download
    assert rejected.status == "rejected" and rejected.download is None
    (public / "path.png").write_bytes(path.preview_png)
    (public / "fail.png").write_bytes(failed.preview_png)
    (public / "path.svg").write_bytes((fix / "path.svg").read_bytes())
    (public / "text_only.svg").write_bytes((fix / "text_only.svg").read_bytes())
    log = public / "vite.log"
    with log.open("w") as output:
        proc = subprocess.Popen(
            [str(ROOT / "node_modules" / ".bin" / "vite"), "--config", str(HERE / "vite.config.ts")],
            cwd=ROOT,
            stdout=output,
            stderr=subprocess.STDOUT,
            env={**os.environ, "SVG826_PUBLIC": str(public)},
        )
    url = "http://127.0.0.1:8766"
    try:
        deadline = time.time() + 40
        last = ""
        while time.time() < deadline:
            if proc.poll() is not None:
                pytest.fail(f"vite exited {proc.returncode}\n{log.read_text(errors='replace')[-2000:]}")
            try:
                with urllib.request.urlopen(url, timeout=1) as res:
                    if res.status == 200:
                        break
            except OSError as exc:
                last = str(exc)
            time.sleep(0.2)
        else:
            pytest.fail(f"vite did not listen ({last})\n{log.read_text(errors='replace')[-2000:]}")
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        try:
            launched = p.chromium.launch()
        except Exception as exc:
            pytest.fail(f"Playwright Chromium did not launch: {exc}")
        yield launched
        launched.close()


def _shot(page, art, name: str) -> None:
    art.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(art / name), full_page=False)


def _save_download(page, button_name: str, expected_name: str, expected: bytes) -> None:
    with page.expect_download() as caught:
        page.locator(".ca-toolbar--image").get_by_role("button", name=button_name).last.click()
    download = caught.value
    assert download.suggested_filename == expected_name
    got = Path(download.path()).read_bytes()
    assert got == expected
    assert hashlib.sha256(got).hexdigest() == hashlib.sha256(expected).hexdigest()


def test_three_product_states_are_local_fixtures(browser, fixture_page, tmp_path):
    # Do not write to /opt/cursor/artifacts (often unwritable in this environment).
    art = tmp_path / "svg826"
    art.mkdir(parents=True, exist_ok=True)
    page = browser.new_page(viewport={"width": 960, "height": 640})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    fix = ROOT / "tests" / "fixtures" / "svg826"
    path_svg = (fix / "path.svg").read_bytes()
    text_svg = (fix / "text_only.svg").read_bytes()

    page.goto(f"{fixture_page}/?state=path")
    page.wait_for_function("() => window.__svg826Ready === true", timeout=30000)
    page.wait_for_selector(".ca-toolbar--image", timeout=15000)
    page.wait_for_selector("[data-testid=svg-checker] img", timeout=15000)
    assert "LOCAL FIXTURE" in page.locator(".ca-fixture-banner").inner_text()
    assert page.locator(".ca-toolbar--image").get_by_role("button", name="下载").count() >= 1
    assert page.locator(".ca-gen-card__error").count() == 0
    assert page.locator("[data-testid=svg-preview-failed]").count() == 0
    checker = art / "01-checker-face.png"
    page.locator("[data-testid=svg-checker]").screenshot(path=str(checker))
    face = Image.open(checker).convert("RGB")
    corner, neighbor = face.getpixel((4, 4)), face.getpixel((12, 4))
    assert corner != neighbor
    assert corner != (0, 170, 0) and neighbor != (0, 170, 0)
    mid = face.getpixel((face.size[0] // 2, face.size[1] // 2))
    assert mid[1] > 120 and mid[0] < 90
    _save_download(page, "下载", "path.svg", path_svg)
    _shot(page, art, "01-path-preview.png")

    page.goto(f"{fixture_page}/?state=failed")
    page.wait_for_function("() => window.__svg826Ready === true", timeout=30000)
    page.wait_for_selector(".ca-toolbar--image", timeout=15000)
    placeholder = page.locator("[data-testid=svg-preview-failed]")
    placeholder.wait_for()
    assert placeholder.locator("img").count() == 0
    assert "预览失败，原 SVG 仍可下载。" in placeholder.inner_text()
    assert page.locator(".ca-toolbar--image").get_by_role("button", name="预览失败，原 SVG 仍可下载。").count() >= 1
    failed_face = art / "02-fail-face.png"
    placeholder.screenshot(path=str(failed_face))
    blank = Image.open(failed_face).convert("RGB")
    assert blank.getpixel((2, 2))[0] > 200
    assert blank.getpixel((2, 2)) != (0, 0, 0)
    _save_download(page, "预览失败，原 SVG 仍可下载。", "text_only.svg", text_svg)
    _shot(page, art, "02-preview-failed-download.png")

    page.goto(f"{fixture_page}/?state=rejected")
    page.wait_for_function("() => window.__svg826Ready === true", timeout=30000)
    page.wait_for_selector(".ca-gen-card__error", timeout=15000)
    assert "不会提供下载" in page.locator(".ca-gen-card__error").inner_text()
    assert page.locator(".ca-toolbar--image").count() == 0
    assert page.locator("a[download]").count() == 0
    assert page.locator("[data-testid=svg-preview-failed]").count() == 0
    assert page.locator("[data-testid=svg-checker]").count() == 0
    _shot(page, art, "03-rejected-no-download.png")

    page.close()
    assert not errors, errors


def test_frame_downloads_original_svg(browser, fixture_page):
    from zipfile import ZipFile

    page = browser.new_page(viewport={"width": 1200, "height": 760})
    page.goto(f"{fixture_page}/?frame")
    original = (ROOT / "tests/fixtures/svg826/path.svg").read_bytes()
    page.route("**/comfyart/svg_download?*", lambda route: route.fulfill(body=original, content_type="image/svg+xml"))
    with page.expect_download() as batch:
        page.get_by_title("批量下载", exact=True).click()
    with page.expect_download() as archive:
        page.get_by_title("打包下载", exact=True).click()
    with ZipFile(archive.value.path()) as z:
        assert z.namelist() == ["path.svg"]
        assert z.read("path.svg") == original
    assert batch.value.suggested_filename == "path.svg"
    assert batch.value.path().read_bytes() == original
    # Grouping layers for layout must not remove originals or collide on unzip.
    page.goto(f"{fixture_page}/?frame&groups")
    png = page.request.get(f"{fixture_page}/path.png").body()
    with page.expect_download() as grouped:
        page.get_by_title("打包下载", exact=True).click()
    with ZipFile(grouped.value.path()) as z:
        assert z.namelist() == ["path.svg", "Mark.png", "mark-2.png"]
        assert [z.read(n) for n in z.namelist()] == [original, png, png]
        assert {item.date_time for item in z.infolist()} == {(1980, 1, 1, 0, 0, 0)}
    page.route("**/comfyart/svg_download?*", lambda route: route.fulfill(status=404, body="missing"))
    with page.expect_console_message(predicate=lambda msg: "请求失败（path.svg）" in msg.text):
        page.get_by_title("打包下载", exact=True).click()
    page.close()


def test_multi_selection_downloads_original_svg_and_png(browser, fixture_page):
    original = (ROOT / "tests/fixtures/svg826/path.svg").read_bytes()
    page = browser.new_page(viewport={"width": 1200, "height": 760})
    try:
        page.route("**/comfyart/svg_download?*", lambda route: route.fulfill(body=original, content_type="image/svg+xml"))
        page.goto(f"{fixture_page}/?multi")
        png = page.request.get(f"{fixture_page}/path.png").body()
        page.locator(".ca-toolbar").get_by_title("下载", exact=True).click()
        downloads = []
        page.on("download", lambda download: downloads.append(download))
        with page.expect_event("download", predicate=lambda _: len(downloads) == 2):
            page.locator(".ca-menu--bar").get_by_role("button", name="下载", exact=True).click()
        assert sorted(download.suggested_filename for download in downloads) == ["Mark.png", "path.svg"]
        assert {download.suggested_filename: download.path().read_bytes() for download in downloads} == {
            "path.svg": original,
            "Mark.png": png,
        }
    finally:
        page.close()


def test_multi_selection_checks_all_files_before_downloading(browser, fixture_page):
    page = browser.new_page(viewport={"width": 1200, "height": 760})
    downloads = []
    try:
        page.goto(f"{fixture_page}/?multi")
        page.on("download", lambda download: downloads.append(download))
        original = b'<svg xmlns="http://www.w3.org/2000/svg"><title>First</title></svg>'
        page.route("**/comfyart/svg_download?*", lambda r: r.fulfill(body=original, content_type="image/svg+xml"))
        page.route("**/path.png", lambda r: r.fulfill(status=404) if r.request.resource_type == "fetch" else r.continue_())
        page.locator(".ca-toolbar").get_by_title("下载", exact=True).click()
        with page.expect_console_message(predicate=lambda msg: "请求失败（Mark.png）" in msg.text):
            page.locator(".ca-menu--bar").get_by_role("button", name="下载", exact=True).click()
        assert not downloads
    finally:
        page.close()
