"""Check that downloaded SVG keeps rich text editable and styled."""

from pathlib import Path
import re
import xml.etree.ElementTree as ET

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401

SVG = "{http://www.w3.org/2000/svg}"
HTML = "{http://www.w3.org/1999/xhtml}"


async def test_svg_download_preserves_rich_text_as_native_svg(app_url, mock_ws):
    leading, marked, trailing = "A<&", '重点>"', "B"
    after_break, next_paragraph = "折行&", "段落<"
    plain = f"{leading}{marked}{trailing}\n{after_break}\n{next_paragraph}"
    rich = {
        "type": "doc",
        "content": [
            {
                "type": "paragraph",
                "content": [
                    {"type": "text", "text": leading},
                    {
                        "type": "text",
                        "text": marked,
                        "marks": [
                            {"type": "bold"},
                            {"type": "textStyle", "attrs": {"color": "#c02652"}},
                        ],
                    },
                    {"type": "text", "text": trailing},
                    {"type": "hardBreak"},
                    {"type": "text", "text": after_break},
                ],
            },
            {"type": "paragraph", "content": [{"type": "text", "text": next_paragraph}]},
        ],
    }

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1[:/])"), lambda route: route.abort())
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
            await page.goto(app_url + "?project=svg-native-rich-text&new=1")
            await page.wait_for_function("!!window.__caEditor && !new URL(location.href).searchParams.has('new')")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")
            await page.evaluate("""({ text, rich }) => {
              const editor = window.__caEditor;
              const frame = 'shape:svg-rich-frame';
              editor.createShape({id: frame, type: 'frame', x: 300, y: 200,
                props: {w: 480, h: 270, name: 'Editable rich SVG'}});
              editor.createShape({id: 'shape:svg-rich-text', type: 'ca-text', parentId: frame,
                x: 20, y: 20, props: {text, rich, font: 'Arial', size: 32,
                  weight: 400, color: '#345678'}});
              editor.select(frame);
            }""", {"text": plain, "rich": rich})
            await page.wait_for_function("window.__caEditor.getShape('shape:svg-rich-text').props.h > 1")
            await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="导出选项")
            await dialog.get_by_role("button", name=re.compile(r"\bSVG\b", re.I)).click()
            async with page.expect_download() as pending:
                await dialog.get_by_role("button", name="导出", exact=True).click()
            download = await pending.value
            assert download.suggested_filename.endswith(".svg")
            svg = Path(await download.path()).read_text(encoding="utf-8")

            root = ET.fromstring(svg)
            assert root.tag == f"{SVG}svg"
            assert root.find(f".//{SVG}foreignObject") is None
            assert all(not element.tag.startswith(HTML) for element in root.iter())

            # Let Chromium resolve inherited styles and SVG positioning. Inspect
            # characters so a valid export can split or nest its tspans freely.
            preview = await context.new_page()
            characters = await preview.evaluate("""svg => {
              const xml = new DOMParser().parseFromString(svg, 'image/svg+xml');
              const drawing = document.body.appendChild(document.importNode(xml.documentElement, true));
              return Array.from(drawing.querySelectorAll('text')).flatMap(text => {
                const walker = document.createTreeWalker(text, NodeFilter.SHOW_TEXT);
                const characters = [];
                let index = 0;
                while (walker.nextNode()) {
                  const node = walker.currentNode;
                  const owner = node.parentElement;
                  const style = getComputedStyle(owner);
                  for (const value of node.data) {
                    const point = text.getStartPositionOfChar(index++).matrixTransform(text.getScreenCTM());
                    characters.push({value, y: point.y, fill: style.fill,
                      weight: Number(style.fontWeight), inTspan: !!owner.closest('tspan')});
                  }
                }
                return characters;
              });
            }""", svg)
        finally:
            await browser.close()

    assert "".join(character["value"] for character in characters) == plain.replace("\n", "")
    assert all(character["inTspan"] for character in characters)
    marked_start = len(leading)
    marked_end = marked_start + len(marked)
    assert all(character["fill"] == "rgb(192, 38, 82)" and character["weight"] >= 700
               for character in characters[marked_start:marked_end])
    unmarked = characters[:marked_start] + characters[marked_end:]
    assert all(character["fill"] == "rgb(52, 86, 120)" and character["weight"] == 400
               for character in unmarked)

    first_line_end = marked_end + len(trailing)
    paragraph_start = first_line_end + len(after_break)
    first_line = characters[:first_line_end]
    break_line = characters[first_line_end:paragraph_start]
    paragraph_line = characters[paragraph_start:]
    assert max(character["y"] for character in first_line) < min(character["y"] for character in break_line)
    assert max(character["y"] for character in break_line) < min(character["y"] for character in paragraph_line)
