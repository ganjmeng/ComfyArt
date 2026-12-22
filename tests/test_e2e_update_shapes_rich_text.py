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
