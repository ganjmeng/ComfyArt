"""Native SVG labels must match CSS casing across rich marks and soft wraps."""
from pathlib import Path
from xml.etree import ElementTree

import pytest

from test_e2e_comment_edit import app_url, mock_ws, pw  # noqa: F401

pytestmark = pytest.mark.skipif(not (Path(__file__).parents[1] / "dist/index.html").is_file(), reason="needs built dist/")

BOARD = """async () => {
  const ed = window.__caEditor, id = 'shape:case-proof'
  ed.createShape({id, type:'frame', x:50, y:50, props:{w:460,h:440,name:'Casing'}})
  const label = (y,text,props={}) => ed.createShape({type:'ca-text',parentId:id,x:10,y,
    props:{text,size:25,font:'DejaVu Sans',weight:400,transform:'capitalize',...props}})
  label(10,'after-hours')
  label(60,'moonlight',{rich:{type:'doc',content:[{type:'paragraph',content:[
    {type:'text',text:'moon',marks:[{type:'bold'}]}, {type:'text',text:'light'}]}]}})
  label(110,'straße',{transform:'uppercase'})
  label(160,'observatory',{w:76,autoSize:false})
  ed.select(id)
  ed.zoomToFit({duration:0})
  await document.fonts.ready
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
}"""


def check_labels(svg):
    labels = {''.join(t.itertext()): t for t in svg.iter('{http://www.w3.org/2000/svg}text')}
    assert set(labels) == {'After-Hours', 'Moonlight', 'STRASSE', 'Observatory'}
    a, b = labels['Moonlight']
    assert 'font-weight: 700' in a.get('style') and 'font-weight: 400' in b.get('style')
    assert len(labels['Observatory']) > 1


async def test_native_svg_casing(app_url):
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as error:
            pytest.skip(f"Chromium not available: {error}")
        try:
            page = await browser.new_page(accept_downloads=True)
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
            await page.goto(app_url + "?project=svg-casing-proof&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await page.evaluate(BOARD)
            await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="导出选项")
            await dialog.get_by_role("button", name="SVG", exact=True).click()
            async with page.expect_download() as pending:
                await dialog.get_by_role("button", name="导出", exact=True).click()
            check_labels(ElementTree.parse(await (await pending.value).path()).getroot())
        finally:
            await browser.close()
