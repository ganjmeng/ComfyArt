"""Replay groups of archived PNGs through unmodified import, project save, cold open and download."""
import json
import os
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from shutil import which
from urllib.parse import urljoin

import pytest
from PIL import Image
from test_e2e_comment_edit import app_url, mock_ws, pw
from test_skill_e2e_portrait_studio import ws_forward

CASE = Path(os.environ["CASE_DIR"])
SOURCES = json.loads((CASE / "sources.json").read_text())
GROUPS = {}
for label in sorted(SOURCES):
    group, = re.fullmatch(r"(.+?)[0-9]+", label).groups()
    GROUPS.setdefault(group, []).append(label)


async def canvas(page):
    return await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
      .filter(s => s.type === 'image').map(s => {
        const a = window.__caEditor.getAsset(s.props.assetId)
        return {id:s.id, asset:a.id, src:a.props.src, pixels:[a.props.w,a.props.h],
                display:[s.props.w,s.props.h], x:s.x, y:s.y}
      })""")


async def export_png(page, shape, path):
    await page.keyboard.press("Escape")
    await page.evaluate("id => {window.__caEditor.select(id)}", shape["id"])
    await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
    dialog = page.locator(".ca-modal").filter(has_text="导出选项")
    await dialog.get_by_role("button", name="1x", exact=True).click()
    async with page.expect_download() as pending:
        await dialog.get_by_role("button", name="导出", exact=True).click()
    await (await pending.value).save_as(path)


async def download_original(page, shape, path):
    point = await page.evaluate("""id => {
      const ed = window.__caEditor
      ed.select(id)
      ed.zoomToSelection({animation:{duration:0}})
      const {x,y}=ed.pageToScreen(ed.getShapePageBounds(id).center)
      return {x,y}
    }""", shape["id"])
    await page.mouse.click(point["x"], point["y"], button="right")
    await page.get_by_role("menuitem", name="放大查看", exact=True).click()
    lightbox = page.locator(".ca-lightbox")
    async with page.expect_download() as pending:
        await lightbox.locator("a[download]").press("Enter")
    await (await pending.value).save_as(path)
    await page.keyboard.press("Escape")
    await lightbox.wait_for(state="hidden")


@pytest.mark.parametrize("group", GROUPS)
async def test_archived_group(app_url, mock_ws, ws_forward, group):
    pin = json.loads((CASE / "pin.json").read_text())
    assert subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True
    ).splitlines() == [pin[key] for key in ("head", "tree", "dist")]
    labels = GROUPS[group]
    assert len(labels) == 3
    sources = {label: Path(os.environ["INPUT_ROOT"]) / SOURCES[label]["path"] for label in labels}
    outputs = {label: Path(os.environ["QA_OUT"]) / label for label in labels}
    by_hash = {}
    for label in labels:
        digest = sha256(sources[label].read_bytes()).hexdigest()
        assert digest == SOURCES[label]["sha256"]
        assert digest not in by_hash
        by_hash[digest] = label
        outputs[label].mkdir()

    project = "archive-" + group
    async with pw.async_playwright() as p:
        for cold in (False, True):
            browser = await p.chromium.launch(executable_path=which("chromium"))
            try:
                ctx = await browser.new_context(locale="zh-CN", accept_downloads=True)
                await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda r: r.abort())
                await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda sock: ws_forward.append(sock))
                page = await ctx.new_page()
                await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
                await page.goto(app_url + "?project=" + project + ("" if cold else "&new=1"))
                await page.locator(".ca-composer__mode").wait_for()
                await page.locator(".lm-loader").wait_for(state="hidden")
                await page.keyboard.press("Escape")
                if not cold:
                    assert not await canvas(page)
                    await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files(
                        [str(src) for src in sources.values()]
                    )
                await page.wait_for_function("""count => {
                  const ed = window.__caEditor
                  const shapes = ed.getCurrentPageShapes().filter(s => s.type === 'image')
                  return shapes.length === count && shapes.every(
                    s => ed.getAsset(s.props.assetId)?.props.src.includes('/view?'))
                }""", arg=len(labels))
                matched = {}
                for shape in await canvas(page):
                    response = await page.request.get(urljoin(page.url, shape["src"]))
                    assert response.ok
                    digest = sha256(await response.body()).hexdigest()
                    assert digest in by_hash, f"Unexpected asset checksum: {digest}"
                    label = by_hash[digest]
                    assert label not in matched, f"Repeated asset: {label}"
                    assert shape["pixels"] == SOURCES[label]["pixels"]
                    matched[label] = shape
                assert matched.keys() == sources.keys()
                if cold:
                    assert matched == saved
                    for label, shape in matched.items():
                        original = outputs[label] / "original.png"
                        await download_original(page, shape, original)
                        assert sha256(original.read_bytes()).hexdigest() == SOURCES[label]["sha256"]
                        await export_png(page, shape, outputs[label] / "after.png")
                else:
                    saved = matched
                    for label, shape in matched.items():
                        await export_png(page, shape, outputs[label] / "before.png")
                    record_ids = {shape[key] for shape in saved.values() for key in ("id", "asset")}
                    for _ in range(80):
                        response = await page.request.get(urljoin(page.url, "/api/comfyart/projects/" + project))
                        if response.ok and record_ids.issubset((await response.json())["document"]["store"]):
                            break
                        await page.wait_for_timeout(150)
                    else:
                        pytest.fail("project did not persist all three images and assets")
            finally:
                await browser.close()
    assert not mock_ws["submits"] and not mock_ws["quotes"]
    for label, out in outputs.items():
        shape = saved[label]
        with (
            Image.open(out / "before.png") as before,
            Image.open(out / "after.png") as after,
            Image.open(sources[label]) as original,
        ):
            assert before.format == after.format == "PNG"
            assert before.size == after.size == tuple(shape["display"])
            after_rgba = after.convert("RGBA").tobytes()
            assert before.convert("RGBA").tobytes() == after_rgba
            result = dict(
                original=SOURCES[label]["pixels"],
                display=shape["display"],
                cold_rgba_equal=True,
                source_rgba_equal=original.convert("RGBA").tobytes() == after_rgba,
                hashes={f.name: sha256(f.read_bytes()).hexdigest() for f in sorted(out.glob("*.png"))},
            )
        (out / "receipt.json").write_text(json.dumps(result, indent=2) + "\n")
