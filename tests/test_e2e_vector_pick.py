"""Point picking on layered artwork must follow the path, including its counters."""
from pathlib import Path

import pytest

from test_e2e_comment_edit import app_url, mock_ws, pw  # noqa: F401


@pytest.mark.skipif(not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file(), reason="needs built dist/")
async def test_pick_path_through_counter(app_url):
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            context = await browser.new_context()
            page = await context.new_page()
            await page.goto(app_url + "?project=vector-pick&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await check_path_picking(page)
        finally:
            await browser.close()


async def check_path_picking(page):
    # Both contours run clockwise. Only the even-odd fill rule leaves the inner one clear.
    x, y = await page.evaluate("""() => {
      const e = window.__caEditor
      const add = (id, x, y, props) => e.createShape({
        id: 'shape:' + id, type: 'ca-shape', x, y, props: {stroke: '', ...props}
      })
      add('paper', 0, 0, {kind: 'rect', w: 480, h: 400, fill: '#fff5dd'})
      add('sun', 180, 140, {kind: 'ellipse', w: 120, h: 120, fill: '#ef542c'})
      add('arch', 80, 40, {kind: 'path', w: 320, h: 320, fill: '#10394a',
        d: 'M 0 0.5 C 0 -0.16667 1 -0.16667 1 0.5 L 1 1 L 0 1 Z ' +
           'M 0.25 0.5 C 0.25 0.16667 0.75 0.16667 0.75 0.5 L 0.75 0.85 L 0.25 0.85 Z'})
      e.setCurrentTool('select')
      e.selectNone()
      e.zoomToFit({animation: {duration: 0}, targetZoom: 1})
      const p = e.pageToScreen({x: 240, y: 200})
      return [p.x, p.y]
    }""")
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x, y + 32, steps=8)
    await page.mouse.up()
    await page.wait_for_function("window.__caEditor.getPath() === 'select.idle'")
    result = await page.evaluate("""() => {
      const e = window.__caEditor
      const hit = (x, y) => e.getShapeAtPoint({x, y})?.id
      const arch = e.getShape('shape:arch')
      const hits = [hit(240, 200), hit(90, 54), hit(116, 208), e.isPointInShape(arch, {x: 240, y: 200})]
      const positions = [e.getShape('shape:sun').y, arch.y]
      e.updateShape({id: arch.id, type: arch.type, props: {
        fill: '#00000000', stroke: '#10394a', strokeWidth: 8, d: 'M 0 1 L 0.5 0 L 1 1'
      }})
      const stroke = [hit(240, 300), hit(160, 200)]
      e.updateShape({id: arch.id, type: arch.type, props: {
        d: 'M 0 0.5 L 1 0.5', dash: 'dashed', strokeWidth: 10
      }})
      return {hits, positions, stroke, dash: [hit(100, 200), hit(120, 200)]}
    }""")
    assert result["hits"] == ["shape:sun", "shape:paper", "shape:arch", False]
    assert result["positions"][0] > 140 and result["positions"][1] == 40
    assert result["dash"] == ["shape:arch", "shape:paper"]
    assert result["stroke"] == ["shape:paper", "shape:arch"]
