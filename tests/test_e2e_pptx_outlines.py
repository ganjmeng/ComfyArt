"""Browser regression for editable PowerPoint text outlines and layer opacity."""
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
}


@pytest.mark.parametrize("case", ["outline", "opacity"])
async def test_editable_pptx_text_outline(app_url, mock_ws, case):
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
            await page.goto(app_url + f"?project=pptx-text-{case}&new=1")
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

            if case == "opacity":
                await check_opacity(page, frame, export_slide)
                assert not mock_ws["quotes"] and not mock_ws["submits"]
                return

            ids = []
            for y, (text, size, _, _) in zip((35, 90), labels):
                shape = await command("add_text", {
                    "frame": frame, "x": 35, "y": y, "width": 230, "text": text,
                    "font": "Arial", "font_size": size, "color": "#183448",
                })
                ids.append(shape["id"])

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


async def check_opacity(page, frame, export_slide):
    await page.evaluate("""frame => {
        const editor = window.__caEditor
        function label(text, y, color, opacity, rich = null) {
            const id = 'shape:' + text
            editor.createShape({id, type:'ca-text', parentId:frame, x:30, y, opacity,
                props:{text, color, rich, w:260, h:36, autoSize:false, font:'Arial', size:20}})
            return id
        }
        label('Copper', 25, '#23567A', 0.4)
        label('Draft', 166, '#673C60', 0)
        const grouped = label('Juniper', 72, '#98724166', 1)
        const rich = label('CinderIrisCrest', 119, '#304C6299', 0.4, {
            type:'doc', content:[{type:'paragraph', content:[
                {type:'text', text:'Cinder'},
                {type:'text', text:'Iris', marks:[{type:'textStyle', attrs:{color:'#AA436D66'}}]},
                {type:'text', text:'Crest', marks:[{type:'textStyle', attrs:{color:'#376C37'}}]},
            ]}]
        })
        editor.groupShapes([grouped, rich], {select:false})
        editor.updateShape({id:editor.getShape(rich).parentId, type:'group', opacity:0.5})
        const tracked = label('Tracked', 210, '#23567A', 0.8)
        editor.updateShape({id:tracked, type:'ca-text', props:{letter:2}})
        const assetId = 'asset:index'
        const src = document.createElement('canvas').toDataURL()
        editor.createAssets([{id:assetId, typeName:'asset', type:'image', meta:{},
            props:{w:300, h:150, name:'index.png', src, mimeType:'image/png', isAnimated:false}}])
        editor.createShape({type:'image', parentId:frame, x:310, y:30, opacity:0.42,
            props:{assetId, w:120, h:60}})
    }""", frame)
    slide = await export_slide()
    # The tracked label is rendered once. Only the original image needs a native alpha.
    assert len(slide.findall(".//p:pic", NS)) == 2
    (alpha,) = slide.findall(".//p:pic//a:blip/a:alphaModFix", NS)
    assert alpha.get("amt") == "42000"
    runs = []
    for run in slide.findall(".//a:r", NS):
        rgb = run.find("a:rPr/a:solidFill/a:srgbClr", NS)
        runs.append((run.findtext("a:t", namespaces=NS), rgb.get("val"), rgb.find("a:alpha", NS).get("val")))
    # Group × layer × color alpha. A run color replaces the base color, including its alpha.
    assert sorted(runs) == [
        ("Cinder", "304C62", "12000"), ("Copper", "23567A", "40000"),
        ("Crest", "376C37", "20000"), ("Iris", "AA436D", "8000"),
        ("Juniper", "987241", "20000"),
    ]
