"""Browser regression for preserving native rich text in Agent updates."""
import pytest

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401
from test_e2e_default_agent import fake_tools  # noqa: F401


@pytest.mark.parametrize("year", ["2026", "2027"], ids=["same-text", "edit-year"])
async def test_update_shapes_preserves_rich_text(app_url, fake_tools, year):
    title, old_date = "Registration", " opens May 4, 2026"
    bold = [{"type": "bold"}]
    date_marks = [{"type": "italic"}, {"type": "textStyle", "attrs": {"color": "#245dab"}}]
    rich = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "text", "text": title, "marks": bold},
        {"type": "text", "text": old_date, "marks": date_marks},
    ]}]}
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as exc:
            pytest.skip(f"chromium not available: {exc}")
        try:
            page = await browser.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.e2e', '1')")
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.wait_for_function("window.__caEditor && window.__comfyartE2E?.command")
            shape_id = "shape:registration-notice"
            await page.evaluate("""(shape) => { window.__caEditor.createShape(shape) }""", {
                "id": shape_id, "type": "ca-text", "x": 100, "y": 100,
                "props": {"text": title + old_date, "rich": rich},
            })
            date = old_date.replace("2026", year)
            result = await page.evaluate("""(update) => window.__comfyartE2E.command(
                'update_shapes', {updates: [update]})""", {"id": shape_id, "text": title + date})
            assert result == {"ok": True, "result": {"updated": [shape_id]}}
            props = await page.evaluate("(id) => window.__caEditor.getShape(id).props", shape_id)
            assert props["text"] == title + date
            assert props["rich"] is not None
            (paragraph,) = props["rich"]["content"]
            actual = [(char, node.get("marks", [])) for node in paragraph["content"] for char in node["text"]]
            assert actual == [(char, bold) for char in title] + [(char, date_marks) for char in date]
        finally:
            await browser.close()


async def test_update_shapes_applies_explicit_styles_to_rich_text(app_url, fake_tools):
    title, old_date, new_date = "Registration", " opens May 4, 2026", " opens May 4, 2027"
    rich = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "text", "text": title, "marks": [{"type": "bold"}]},
        {"type": "text", "text": old_date, "marks": [
            {"type": "italic"},
            {"type": "textStyle", "attrs": {
                "fontSize": "18px", "fontFamily": "monospace", "color": "#245dab",
            }},
        ]},
    ]}]}
    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as exc:
            pytest.skip(f"chromium not available: {exc}")
        try:
            page = await browser.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.e2e', '1')")
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.wait_for_function("window.__caEditor && window.__comfyartE2E?.command")
            shape_id = "shape:styled-notice"
            await page.evaluate("(shape) => void window.__caEditor.createShape(shape)", {
                "id": shape_id, "type": "ca-text", "x": 100, "y": 100,
                "props": {"text": title + old_date, "rich": rich, "size": 24,
                          "font": "sans-serif", "weight": 400, "color": "#304050"},
            })
            box = page.locator(f'[data-shape-id="{shape_id}"] .ca-text__box')

            async def update(**styles):
                result = await page.evaluate("""(update) => window.__comfyartE2E.command(
                    'update_shapes', {updates: [update]})""", {"id": shape_id, **styles})
                assert result == {"ok": True, "result": {"updated": [shape_id]}}

            async def rendered_characters():
                return await box.evaluate("""(box) => {
                    const nodes = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
                    const characters = [];
                    for (let node; (node = nodes.nextNode());) {
                        const {fontSize, fontFamily, fontWeight, fontStyle, color} =
                            getComputedStyle(node.parentElement);
                        for (const char of node.textContent) {
                            characters.push([char, fontSize, fontFamily, fontWeight, fontStyle, color]);
                        }
                    }
                    return characters;
                }""")

            await update(font_size=32)
            await pw.expect(box).to_have_css("font-size", "32px")
            assert await rendered_characters() == [
                [char, "32px", "sans-serif", "700", "normal", "rgb(48, 64, 80)"]
                for char in title
            ] + [
                [char, "32px", "monospace", "400", "italic", "rgb(36, 93, 171)"]
                for char in old_date
            ]

            await update(text=title + new_date, font_weight=500, color="#734a24", font="serif")
            await pw.expect(box).to_have_text(title + new_date)
            assert await rendered_characters() == [
                [char, "32px", "serif", "500", style, "rgb(115, 74, 36)"]
                for text, style in [(title, "normal"), (new_date, "italic")]
                for char in text
            ]
        finally:
            await browser.close()
