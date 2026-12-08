import hashlib
import io
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest
from PIL import Image, ImageChops
from playwright.async_api import async_playwright

from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401  (reuse local host)


ROOT = Path(__file__).resolve().parent
OUT = Path(os.environ["CA_COMPARE_OUT"])
BEFORE = Path(os.environ["CA_COMPARE_BEFORE"])
AFTER = Path(os.environ["CA_COMPARE_AFTER"])
CROP = {
    "topLeft": {"x": 0.14 * (1 - 8 / 9), "y": 0},
    "bottomRight": {"x": 0.14 * (1 - 8 / 9) + 8 / 9, "y": 1},
}
COPY = {
    "before": "翻新前", "after": "翻新后", "brand": "木语工坊 KIGU",
    "disclosure": "效果示意 · 非实拍",
}
SOURCE_HASHES = [
    "d6d95d2f667c8e273212aeb65dbe2cc69a3c7934685a07171d84715b72bf059b",
    "b112ca2bd5587056cf6d1a1552e58f5fee4c3078c2f97a862f3f46ac7b1e9782",
]
PROJECT = "native-comparison-proof"
BOARD = "shape:proof-comparison-board"


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def pins():
    cmd = ["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"]
    refs = subprocess.check_output(cmd, text=True).splitlines()
    return dict(zip(("head", "tree", "dist"), refs, strict=True))


async def selection(page, board):
    await page.evaluate("""(id) => {
        const ed = window.__caEditor
        ed.select(id)
        ed.zoomToSelection({animation: {duration: 0}})
    }""", board)


async def export_panel(page, filename, fmt="PNG", scale=1):
    await selection(page, BOARD)
    await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
    modal = page.locator(".ca-modal").filter(has_text="导出选项")
    await modal.get_by_role("button", name=fmt, exact=True).click()
    await modal.get_by_role("button", name=f"{scale}x", exact=True).click()
    async with page.expect_download() as result:
        await modal.get_by_role("button", name="导出", exact=True).click()
    download = await result.value
    await download.save_as(OUT / filename)
    assert await download.failure() is None
    await modal.wait_for(state="hidden")
    pixels = (2048 * scale, 1152 * scale)
    data = (OUT / filename).read_bytes()
    if fmt == "PDF":
        w, h = pixels
        assert f"/MediaBox [0 0 {w} {h}]".encode() in data
        assert f"/Width {w} /Height {h}".encode() in data
        embedded = re.search(rb"/DCTDecode /Length (\d+) >>\nstream\n", data)
        assert embedded is not None
        n = int(embedded[1])
        data = data[embedded.end():embedded.end() + n]
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == ("PNG" if fmt == "PNG" else "JPEG") and image.size == pixels
    return {"name": filename, "format": fmt, "pixels": pixels,
            "sha256": digest((OUT / filename).read_bytes())}


async def assert_sources(page, state, sources):
    assert len(state["sources"]) == 2
    ids = {shape["asset"]["id"] for shape in state["sources"]}
    by_asset = {shape["asset"]["id"]: shape for shape in state["sources"]}
    assert set(item["asset"]["id"] for item in state["images"]) == ids
    for before_sha, asset in zip(SOURCE_HASHES, [shape["asset"] for shape in state["images"]], strict=True):
        assert [asset["w"], asset["h"]] == [2048, 2048]
        response = await page.request.get(urljoin(page.url, asset["src"]))
        assert response.ok and digest(await response.body()) == before_sha
        assert by_asset[asset["id"]]["crop"] is None
    assert {entry["text"] for entry in state["text"]} == set(COPY.values())
    assert len(state["text"]) == 4 and len(state["vector_ids"]) == 4
    for i, shape in enumerate(state["images"]):
        assert shape["id"] not in sources and shape["parent"] == BOARD
        assert (shape["x"], shape["y"], shape["w"], shape["h"]) == (1024 * i, 0, 1024, 1152)
        assert shape["crop"] == CROP


@pytest.mark.asyncio
async def test_editable_comparison_persists_and_exports(app_url, mock_ws):
    contents = [path.read_bytes() for path in (BEFORE, AFTER)]
    assert [digest(data) for data in contents] == SOURCE_HASHES
    outbound = []
    saves = []
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1512, "height": 960}, locale="zh-CN", accept_downloads=True,
            service_workers="block",
        )
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        page.on("request", lambda req: outbound.append((req.method, urlsplit(req.url).path))
                if "/wavespeed/run" in urlsplit(req.url).path else None)
        page.on("response", lambda res: saves.append(res.status) if res.request.method == "PUT"
                and urlsplit(res.url).path.endswith("/projects/" + PROJECT) else None)
        await page.goto(app_url + f"?project={PROJECT}&new=1")
        await page.locator(".ca-composer__mode").wait_for()
        await page.wait_for_function("!new URL(location.href).searchParams.has('new')")
        await page.keyboard.press("Escape")

        names = ["approved-before.jpg", "approved-after.jpg"]
        await page.locator('.ca-composer__foot input[type="file"]').set_input_files([
            {"name": name, "mimeType": "image/jpeg", "buffer": body}
            for name, body in zip(names, contents, strict=True)
        ])
        await page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip").nth(1).wait_for()
        initial = await page.evaluate("""(names) => names.map(name => {
          const editor = window.__caEditor;
          const shape = editor.getCurrentPageShapes().find(shape => shape.type === 'image' &&
            editor.getAsset(shape.props.assetId)?.props.name === name);
          return {id: shape.id, x: shape.x, y: shape.y, asset: shape.props.assetId};
        })""", names)
        ids = [entry["id"] for entry in initial]
        await page.screenshot(path=OUT / "01-two-originals.png")
        assert await page.evaluate((ROOT / "assemble.js").read_text(), {
            "sourceIds": ids, "crop": CROP, "copy": COPY,
        }) == BOARD
        capture = (ROOT / "capture.js").read_text()
        original = await page.evaluate(capture, BOARD)
        assert (original["board"]["w"], original["board"]["h"]) == (2048, 1152)
        assert {
            row["id"]: {"id": row["id"], "x": row["x"], "y": row["y"], "asset": row["asset"]["id"]}
            for row in original["sources"]
        } == {row["id"]: row for row in initial}
        await assert_sources(page, original, ids)

        async def saved_project():
            endpoint = urljoin(app_url, f"/comfyart/projects/{PROJECT}")
            for _ in range(30):
                response = await page.request.get(endpoint)
                if response.ok:
                    snapshot = await response.json()
                    if all(key in snapshot["document"]["store"] for key in [BOARD, "shape:proof-disclosure"]):
                        (OUT / "project-snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
                        return
                await page.wait_for_timeout(125)
            raise AssertionError("board and labels never reached persisted project snapshot")

        await saved_project()
        await page.screenshot(path=OUT / "02-native-editable-board.png")
        exports = [await export_panel(page, "first-native-1x.png")]

        await page.reload(wait_until="domcontentloaded")
        await page.wait_for_function("(id) => !!window.__caEditor?.getShape(id)", arg=BOARD)
        await page.locator(".lm-loader").wait_for(state="hidden")
        restored = await page.evaluate(capture, BOARD)
        stable = lambda result: {**result, "sources": {row["id"]: row for row in result["sources"]}}
        assert stable(restored) == stable(original)
        await assert_sources(page, restored, ids)
        await selection(page, BOARD)
        await page.screenshot(path=OUT / "03-reopened-native-board.png")
        exports.append(await export_panel(page, "reopened-native-1x.png"))

        with Image.open(OUT / "first-native-1x.png") as first, Image.open(OUT / "reopened-native-1x.png") as second:
            assert ImageChops.difference(first.convert("RGB"), second.convert("RGB")).getbbox() is None
        exports.append(await export_panel(page, "reopened-native-2x.png", scale=2))
        exports.append(await export_panel(page, "reopened-native-1x.jpg", fmt="JPG"))
        exports.append(await export_panel(page, "reopened-native-1x.pdf", fmt="PDF"))
        await page.evaluate("""(id) => {
            const editor = window.__caEditor;
            editor.setEditingShape(id);
        }""", "shape:proof-disclosure")
        field = page.locator(".ca-text [contenteditable=true]")
        await field.wait_for()
        assert COPY["disclosure"] in (await field.inner_text())
        await page.screenshot(path=OUT / "04-native-disclosure-editable.png")

        assert saves and all(status == 200 for status in saves)
        assert not outbound and not mock_ws["submits"]
        assert not mock_ws["quotes"]
        evidence = {
            "verified": True, "pins": pins(), "board": restored, "source_hashes_before_then_after": SOURCE_HASHES,
            "source_asset_ids_reused": True, "native_text_editable_after_reload": True,
            "project_save_statuses": saves, "canvas_provider_run_requests": outbound,
            "supplier_submits": len(mock_ws["submits"]), "supplier_quotes": len(mock_ws["quotes"]),
            "assembly_implementation": "External test fixture using only existing editor APIs.",
            "exports": exports,
            "exports_decode_to_identical_pixels": True,
        }
        (OUT / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        await browser.close()
