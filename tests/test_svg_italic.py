"""Check italic font handling in editable SVGs downloaded from the toolbar."""

from xml.etree import ElementTree as ET
import re
import shutil
import subprocess
import sys

import pytest

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401


async def test_svg_download_distinguishes_synthetic_and_native_italic(app_url, mock_ws):
    if not sys.platform.startswith("linux"):
        pytest.skip("Requires the Linux Chromium font fixture")
    fc_list = shutil.which("fc-list")
    if fc_list is None:
        pytest.skip("fontconfig is needed to check the SVG export fonts")
    for pattern in ("Noto Sans CJK SC", "DejaVu Serif:style=Italic"):
        if not subprocess.check_output([fc_list, pattern, "-f", "%{family}\n"]).strip():
            pytest.skip(f"SVG italic regression requires {pattern}")

    runs = [
        {"type": "text", "text": "Trail·"},
        {"type": "text", "text": "行走 Walk", "marks": [{"type": "italic"}]},
        {"type": "text", "text": "Fern", "marks": [
            {"type": "italic"}, {"type": "textStyle", "attrs": {"fontFamily": "DejaVu Serif"}},
        ]},
    ]
    plain = "".join(run["text"] for run in runs)
    rich = {"type": "doc", "content": [{"type": "paragraph", "content": runs}]}

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1[:/])"), lambda route: route.abort())
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
            await page.goto(app_url + "?project=svg-italic-font-faces&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await page.evaluate("""({ text, rich }) => {
              const editor = window.__caEditor;
              const frame = 'shape:italic-font-frame';
              editor.createShape({id: frame, type: 'frame', x: 280, y: 180,
                props: {w: 460, h: 180, name: 'Italic font faces'}});
              editor.createShape({id: 'shape:italic-font-text', type: 'ca-text', parentId: frame,
                x: 24, y: 24, props: {text, rich, font: 'Noto Sans CJK SC', size: 30,
                  weight: 400, color: '#273648'}});
              editor.select(frame);
            }""", {"text": plain, "rich": rich})
            await page.wait_for_function("window.__caEditor.getShape('shape:italic-font-text').props.h > 1")
            await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="导出选项")
            await dialog.get_by_role("button", name=re.compile(r"\bSVG\b", re.I)).click()
            async with page.expect_download() as pending:
                await dialog.get_by_role("button", name="导出", exact=True).click()
            root = ET.parse(await (await pending.value).path())
        finally:
            await browser.close()

    assert root.find(".//{*}foreignObject") is None
    texts = root.findall(".//{http://www.w3.org/2000/svg}text")
    assert ["".join(t.itertext()) for t in texts] == [run["text"] for run in runs]
    regular, synthetic, native = texts
    assert not regular.get("transform") and not native.get("transform")
    # The shear must leave this line's baseline fixed.
    a, b, c, d, x, y = map(float, synthetic.attrib["transform"].removeprefix("matrix(").removesuffix(")").split())
    assert (a, b, d, y) == (1, 0, 1, 0) and c < 0
    span = synthetic.find("{*}tspan")
    assert x + c * float(span.attrib["y"]) == pytest.approx(0)
    assert "font-style: italic" not in span.attrib["style"]
    assert "font-style: italic" in native.find("{*}tspan").attrib["style"]
