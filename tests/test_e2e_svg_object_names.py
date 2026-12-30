"""Explicit vector and text names should round-trip as labels without becoming markup or element IDs."""
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from test_e2e_comment_edit import app_url, mock_ws, pw  # noqa: F401


@pytest.mark.skipif(not (Path(__file__).resolve().parents[1] / "dist/index.html").is_file(), reason="needs built dist/")
async def test_svg_object_names(app_url):
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as error:
            pytest.skip(f"Chromium unavailable: {error}")
        try:
            page = await browser.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
            await page.goto(app_url + "?project=svg-object-names&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await check_names(page)
            await check_text_download(page)
        finally:
            await browser.close()


async def check_names(page):
    name = '标题 & <tag> "🌱"'
    svg = await page.evaluate(r"""async name => {
      const e = window.__caEditor
      const ids = [name, name, '  ', null, 'a\u0001b'].map((value, i) => {
        const id = 'shape:label' + i
        e.createShape({id, type:'ca-shape', x:60*i, y:0, meta:{name:value},
          props:{kind:'ellipse', w:40, h:40, fill:'#ff9922', stroke:''}})
        return id
      })
      const result = await e.toImage(ids, {format:'svg'})
      return result.blob.text()
    }""", name)
    root = ET.fromstring(svg)
    key = '{http://www.inkscape.org/namespaces/inkscape}label'
    groups = [g for g in root.findall('{*}g') if key in g.attrib]
    assert [g.get(key) for g in groups] == [name, name, 'a b']
    assert [g.findtext('.//{*}title') for g in groups] == [name, name, 'a b']
    assert len(root.findall('.//{*}ellipse')) == 5
    assert not root.findall('.//{*}tag')
    ids = [node.get('id') for node in root.iter() if node.get('id')]
    assert name not in ids and len(ids) == len(set(ids))


TEXT_BOARD = r"""async () => {
  const e = window.__caEditor, parentId = 'shape:types'
  e.createShape({id:parentId, type:'frame', x:20, y:20, props:{name:'Edition', w:320, h:220}})
  const names = [' Front & <tag> "月🌱" ', 'Back\u0001cover', '   ', null]
  names.forEach((name,i) => {
    const text = 'ISSUE 01'
    const rich = i === 1 ? {type:'doc',content:[{type:'paragraph',content:[
      {type:'text',text:'ISSUE',marks:[{type:'bold'}]}, {type:'text',text:' 01'}]}]} : null
    e.createShape({type:'ca-text', parentId, x:24, y:10+50*i, meta:{name},
      props:{text,rich,size:24,font:'DejaVu Sans',weight:400,color:'#212121',autoSize:false,w:270}})
  })
  e.select(parentId)
  e.zoomToFit({duration:0})
  await document.fonts.ready
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
}"""


def check_text_names(root):
    key = '{http://www.inkscape.org/namespaces/inkscape}label'
    groups = [g for g in root.findall('.//{*}g') if g.find('{*}text') is not None]
    expected = ['Front & <tag> "月🌱"', 'Back cover', None, None]
    assert [g.get(key) for g in groups] == expected
    assert [g.findtext('{*}title') for g in groups] == expected
    assert [''.join(t.itertext()) for t in root.findall('.//{*}text')] == ['ISSUE 01'] * 4
    assert not root.findall('.//{*}tag') and not root.findall('.//{*}foreignObject')


async def check_text_download(page):
    await page.evaluate(TEXT_BOARD)
    await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
    dialog = page.locator(".ca-modal").filter(has_text="导出选项")
    await dialog.get_by_role("button", name="SVG", exact=True).click()
    async with page.expect_download() as pending:
        await dialog.get_by_role("button", name="导出", exact=True).click()
    check_text_names(ET.parse(await (await pending.value).path()).getroot())
