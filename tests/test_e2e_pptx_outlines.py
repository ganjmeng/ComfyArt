"""Browser regression for editable PowerPoint text outlines."""
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
}


async def test_editable_pptx_text_outline(app_url, mock_ws):
    width = 480
    labels = [("Harbor Notes", 18, 0, "#294EA8"), ("Tide Chart", 48, 28, "#DE6921")]

    async with pw.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch()
        except pw.Error as exc:
            pytest.skip(f"Chromium unavailable: {exc}")
        try:
            page = await browser.new_page(accept_downloads=True, service_workers="block")
            page.set_default_timeout(12000)
            await page.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await page.add_init_script("""{
                localStorage.setItem('comfyart.e2e', '1');
                localStorage.setItem('comfyart.lang', 'zh');
            }""")
            await page.goto(app_url + "?project=pptx-text-outline&new=1")
            await page.wait_for_function("""() => window.__caEditor && window.__comfyartE2E?.command
                && !new URL(location.href).searchParams.has('new')""")
            await page.locator(".lm-loader").wait_for(state="hidden")
            await page.keyboard.press("Escape")

            async def command(action, arguments):
                reply = await page.evaluate(
                    "([action, args]) => window.__comfyartE2E.command(action, args)",
                    [action, arguments],
                )
                assert reply["ok"], reply
                return reply["result"]

            frame = (await command("create_frame", {
                "x": 300, "y": 200, "width": width, "height": 270, "name": "Harbor Field Guide",
            }))["id"]
            ids = []
            for y, (text, size, _, _) in zip((35, 90), labels):
                shape = await command("add_text", {
                    "frame": frame, "x": 35, "y": y, "width": 230, "text": text,
                    "font": "Arial", "font_size": size, "color": "#183448",
                })
                ids.append(shape["id"])

            async def export_slide():
                await page.evaluate("id => void window.__caEditor.select(id)", frame)
                await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
                dialog = page.locator(".ca-modal").filter(has_text="导出选项")
                await dialog.get_by_role("button", name="PPT（可编辑文本）", exact=True).click()
                async with page.expect_download() as pending:
                    await dialog.get_by_role("button", name="导出", exact=True).click()
                download = await pending.value
                assert download.suggested_filename.endswith(".pptx")
                await dialog.wait_for(state="hidden")
                with ZipFile(await download.path()) as deck:
                    return ET.fromstring(deck.read("ppt/slides/slide1.xml"))

            for outlined in (True, False):
                updates = [
                    {"id": shape_id, "rotation": rotation, "text_stroke": color if outlined else ""}
                    for shape_id, (_, _, rotation, color) in zip(ids, labels)
                ]
                assert await command("update_shapes", {"updates": updates}) == {"updated": ids}
                slide = await export_slide()
                assert slide.find(".//p:pic", NS) is None
                text_boxes = {
                    "".join(node.text or "" for node in box.findall("p:txBody//a:t", NS)): box
                    for box in slide.findall(".//p:sp[p:txBody]", NS)
                }
                assert set(text_boxes) == {text for text, *_ in labels}
                for text, size, rotation, color in labels:
                    box = text_boxes[text]
                    assert int(box.find("p:spPr/a:xfrm", NS).get("rot", "0")) == rotation * 60000
                    (run,) = box.findall("p:txBody//a:r", NS)
                    props = run.find("a:rPr", NS)
                    assert props.find("a:solidFill/a:srgbClr", NS).get("val") == "183448"
                    line = props.find("a:ln", NS)
                    if outlined:
                        assert line is not None, text
                        assert line.find("a:solidFill/a:srgbClr", NS).get("val") == color[1:]
                        expected_emu = max(1, size / 24) * 13.333 / width * 914400
                        assert int(line.get("w")) == pytest.approx(expected_emu, abs=2)
                    else:
                        assert line is None, text
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
