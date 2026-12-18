"""Resume a native layer job without filtering its outputs or submitting an erase."""
import asyncio
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin

import pytest
from PIL import Image
from test_e2e_comment_edit import RESULT, SOURCE, app_url, mock_ws, pw  # noqa: F401


def _files():
    buf = BytesIO()
    Image.new("RGBA", (512, 512), (0, 0, 0, 64)).save(buf, "PNG")
    return [SOURCE, SOURCE, RESULT, buf.getvalue(), buf.getvalue()]


@pytest.mark.skipif(not (Path(__file__).parents[1] / "dist/index.html").is_file(), reason="needs dist")
async def test_native_layers_resume(app_url, mock_ws):
    files = dict(zip(["source.png", "0.png", "1.png", "2.png", "3.png"], _files()))
    refs = [dict(filename=name, type="output", subfolder="") for name in list(files)[1:]]
    submitted = []

    import folder_paths
    for name, data in files.items():
        kind = "input" if name == "source.png" else "output"
        (folder_paths.STATE["base"] / kind / name).write_bytes(data)

    async def block(route):
        submitted.append(route.request.url)
        await route.abort()

    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as error:
            pytest.skip(str(error))
        try:
            page = await browser.new_page()
            await page.route("**/prompt", block)
            await page.route("**/wavespeed/run*", block)
            await page.route("**/wavespeed/history/native", lambda r: r.fulfill(json={
                "ws:native": {"status": {"completed": True}, "outputs": {"ws": {"images": refs}}}
            }))
            await page.goto(app_url + "?project=native-layers&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.evaluate("""() => window.__caEditor.createShape({
                type: 'geo', props: {w: 300, h: 300}, meta: {job: {
                    id: 'ws:native', node: 'ws', kind: 'image', name: 'Layers', placer: 'nativeLayers',
                    extra: {source: 'source.png [input]', base: 'Print'}
                }}
            }) && true""")
            for expected in ("geo", "frame"):
                for _ in range(50):
                    response = await page.request.get(urljoin(app_url, "/api/comfyart/projects/native-layers"))
                    if response.ok:
                        records = (await response.json())["document"]["store"].values()
                        if any(r["typeName"] == "shape" and r["type"] == expected for r in records):
                            break
                    await asyncio.sleep(0.2)
                else:
                    pytest.fail(f"{expected} was not saved")
                await page.reload()
                await page.wait_for_function("""() => window.__caEditor?.getCurrentPageShapes()
                    .some(s => s.type === 'frame')""", timeout=18000)
                names = await page.evaluate("""() => {
                    const e = window.__caEditor
                    const f = e.getCurrentPageShapes().find(s => s.type === 'frame')
                    return e.getSortedChildIdsForParent(f.id).map(id => {
                        const s = e.getShape(id)
                        if (s.x || s.y || s.props.w !== f.props.w || s.props.h !== f.props.h) return null
                        return new URL(e.getAsset(s.props.assetId).props.src, location.href).searchParams.get('filename')
                    })
                }""")
                assert names == ["1.png", "0.png", "2.png", "3.png"]
                await page.wait_for_function("""() => {
                    const imgs = [...document.querySelectorAll('.tl-canvas img')]
                    return imgs.filter(img => img.complete && img.naturalWidth > 0).length >= 4
                }""", timeout=10000)
            assert not submitted and not mock_ws["submits"] and not mock_ws["quotes"]
        finally:
            await browser.close()
