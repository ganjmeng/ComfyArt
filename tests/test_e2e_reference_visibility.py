"""Hidden shapes in a linked reference frame stay out of the chat payload."""
from __future__ import annotations

from io import BytesIO
from urllib.parse import urljoin

from PIL import Image
import pytest

from test_a_class_fullapp_e2e_911 import local_agent  # noqa: F401
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401

pw = pytest.importorskip("playwright.async_api")

VISIBLE_NOTE = "Keep the teal edge in the composition."
HIDDEN_NOTE = "Unpublished styling instructions for the second layout."


def _png(name, color):
    buffer = BytesIO()
    Image.new("RGB", (48, 48), color).save(buffer, "PNG")
    return {"name": name, "mimeType": "image/png", "buffer": buffer.getvalue()}


@pytest.mark.parametrize("grouped", [False, True], ids=["direct", "grouped"])
async def test_linked_reference_frame_excludes_hidden_shapes(app_url, mock_ws, local_agent, grouped):
    uploads = [_png("teal-reference.png", "#238287"), _png("violet-reference.png", "#984db2")]

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page()
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            draft = page.locator(".ca-composer__input")
            await draft.wait_for()
            await page.locator(".ca-composer__foot .ca-refbtn").click()
            sources = []
            for image in uploads:
                upload = await page.request.post(urljoin(app_url, "/api/upload/image"), multipart={"image": image})
                sources.append("/api/view?filename=" + (await upload.json())["name"] + "&type=input")
            await page.evaluate("""([sources, notes, grouped]) => {
                const ed = window.__caEditor
                const frame = ed.getCurrentPageShapes().find(s => s.meta.refFrame)
                sources.forEach((src, i) => {
                    const assetId = 'asset:ink' + i
                    const props = { name: 'ink' + i + '.png', src, w: 48, h: 48, mimeType: 'image/png', isAnimated: false }
                    ed.createAssets([{ id: assetId, typeName: 'asset', type: 'image', meta: {}, props }])
                    const layer = { parentId: frame.id, x: i * 300, meta: { hidden: !grouped && i === 1 } }
                    ed.createShapes([
                        { ...layer, id: 'shape:ink' + i, type: 'image', y: 10, props: { assetId, w: 120, h: 120 } },
                        { ...layer, id: 'shape:cue' + i, type: 'ca-text', y: 155, props: { text: notes[i], w: 250, h: 60, size: 20 } },
                    ])
                    if (grouped) {
                        const groupId = 'shape:pair' + i
                        ed.groupShapes(['shape:ink' + i, 'shape:cue' + i], { groupId, select: false })
                        if (i === 1) ed.updateShape({ id: groupId, type: 'group', meta: { hidden: true } })
                    }
                })
                ed.selectNone()
            }""", [sources, [VISIBLE_NOTE, HIDDEN_NOTE], grouped])
            await draft.fill("Use the linked reference frame for the next draft.")
            async with page.expect_request("**/bot/chats/*/send") as sent:
                await draft.press("Enter")
            payload = (await sent.value).post_data_json
            assert [r["src"] for r in payload["refs"]] == sources[:1]
            context = payload["context"]
            linked = [line for line in context.splitlines() if line.startswith("[Linked reference frame ")]
            assert len(linked) == 1 and VISIBLE_NOTE in linked[0]
            assert HIDDEN_NOTE not in context
            assert "shape:cue1" not in context and "shape:ink1" not in context
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
