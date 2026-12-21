"""Check that Chromium downloads editable plain text in SVG without Inkscape."""

from pathlib import Path
import re
import xml.etree.ElementTree as ET

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401

SVG = "{http://www.w3.org/2000/svg}"


async def test_svg_download_preserves_plain_text_as_native_svg(app_url, mock_ws):
    lines = ["English & <type>", '中文 & "文字"']
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1[:/])"), lambda route: route.abort())
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
            await page.goto(app_url + "?project=svg-native-text&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await page.evaluate("""text => {
              const editor = window.__caEditor;
              const frame = 'shape:svg-text-frame';
              editor.createShape({id: frame, type: 'frame', x: 300, y: 200,
                props: {w: 480, h: 270, name: 'Editable SVG'}});
              editor.createShape({id: 'shape:svg-text', type: 'ca-text', parentId: frame,
                x: 20, y: 20, props: {text, font: 'Arial', size: 32, rich: null}});
              editor.createShape({id: 'shape:wrapped', type: 'ca-text', parentId: frame,
                x: 20, y: 140, props: {text: 'peak peak', font: 'monospace', size: 20,
                  w: 80, autoSize: false, transform: 'uppercase', align: 'right'}});
              editor.select(frame);
            }""", "\n".join(lines))
            await page.wait_for_function("window.__caEditor.getShape('shape:svg-text').props.h > 1")
            await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="导出选项")
            await dialog.get_by_role("button", name=re.compile(r"\bSVG\b", re.I)).click()
            async with page.expect_download() as pending:
                await dialog.get_by_role("button", name="导出", exact=True).click()
            download = await pending.value
            assert download.suggested_filename.endswith(".svg")
            svg = Path(await download.path()).read_bytes()
        finally:
            await browser.close()

    root = ET.fromstring(svg)
    assert root.tag == f"{SVG}svg"
    assert root.find(f".//{SVG}foreignObject") is None
    text_lines = []
    for text in root.iter(f"{SVG}text"):
        runs = text.findall(f"{SVG}tspan") or [text]
        text_lines.extend("".join(run.itertext()) for run in runs)
    assert [s.rstrip() for s in text_lines] == lines + ["PEAK", "PEAK"]
    wrapped = list(root.iter(f"{SVG}text"))[-1].findall(f"{SVG}tspan")
    assert float(wrapped[0].get("x")) > 0
    assert float(wrapped[1].get("y")) > float(wrapped[0].get("y"))
    assert b"&amp;" in svg and b"&lt;type" in svg
