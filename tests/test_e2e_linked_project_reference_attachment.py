"""A prepared original also on a linked canvas frame should travel only once."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageDraw
import pytest

from test_a_class_fullapp_e2e_911 import local_agent  # noqa: F401
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401

pw = pytest.importorskip("playwright.async_api")
DRAFT = "Prepare one composition reference and one palette reference."
ROLE = "Use the original portrait composition."
FRAME_NOTE = "Keep the amber accents from the frame."
FILES = ("portrait.png", "palette.png")


def _image(name, base, accent):
    buffer = io.BytesIO()
    image = Image.new("RGB", (72, 88), base)
    draw = ImageDraw.Draw(image)
    draw.ellipse((18, 10, 53, 45), fill=accent)
    draw.rounded_rectangle((7, 48, 64, 81), radius=7, fill=accent)
    image.save(buffer, "PNG")
    return {"name": name, "mimeType": "image/png", "buffer": buffer.getvalue()}


async def test_project_reference_and_linked_frame_keep_distinct_crops(app_url, mock_ws, local_agent):
    import folder_paths

    filename = "linked-frame-crop-mosaic.webp"
    source = Image.new("RGB", (80, 64))
    for y in range(4):
        for x in range(5):
            source.paste((21 + 43 * x, 32 + 54 * y, 11 + 27 * (x + y)),
                         (16 * x, 16 * y, 16 * (x + 1), 16 * (y + 1)))
    source.save(folder_paths.STATE["base"] / "input" / filename, lossless=True)
    boxes = [(8, 8, 48, 40), (32, 16, 72, 56)]
    expected = sorted((part.size, part.tobytes()) for part in map(source.crop, boxes))

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
            origin = urlsplit(app_url).netloc
            await context.route("**/*", lambda route: route.continue_()
                                if urlsplit(route.request.url).netloc == origin else route.abort())
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.e2e','1')")
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            draft = page.locator(".ca-composer__input")
            await pw.expect(draft).to_be_visible()
            frame_toggle = page.locator(".ca-composer__foot .ca-refbtn")
            await frame_toggle.click()
            await pw.expect(frame_toggle).to_have_attribute("data-on", "true")
            await page.wait_for_function("() => window.__comfyartE2E && window.__caEditor?.getCurrentPageShapes()"
                                         ".some(shape => shape.type === 'frame' && shape.meta.refFrame)")
            linked = await page.evaluate("() => window.__caEditor.getCurrentPageShapes()"
                                         ".find(shape => shape.type === 'frame' && shape.meta.refFrame).id")

            async def command(name, **args):
                reply = await page.evaluate("([name, args]) => window.__comfyartE2E.command(name, args)", [name, args])
                assert reply["ok"], reply
                return reply["result"]["id"]

            frame = await command("create_frame", width=400, height=240)
            original = await command("place_image", id="loose:0", frame=frame, x=0, y=0, width=80, height=64,
                                     _attached_image=f"/api/view?filename={filename}&type=input",
                                     crop=dict(left=0, top=0, right=1, bottom=1))
            selected = []
            for i, (left, top, right, bottom) in enumerate(boxes):
                selected.append(await command("place_image", id=original, frame=frame, x=100 + 100 * i, y=0,
                                              width=2 * (right - left), height=2 * (bottom - top),
                                              crop=dict(left=left / 80, top=top / 64, right=right / 80, bottom=bottom / 64)))
            await page.evaluate("([frame, linked, crops]) => { const editor = window.__caEditor; "
                                "editor.reparentShapes(crops, linked); editor.deleteShapes([frame]); "
                                "editor.setSelectedShapes(crops); }", [frame, linked, selected])

            panel = page.get_by_test_id("project-references")
            if not await panel.is_visible():
                await page.get_by_test_id("project-reference-toggle").click()
            await panel.get_by_test_id("project-reference-add").click()
            await page.get_by_role("button", name="Add 2 selected image(s)", exact=True).click()
            cards = panel.get_by_test_id("project-reference-card")
            await pw.expect(cards).to_have_count(2)

            async def pixels(src):
                url = urljoin(app_url, src)
                assert urlsplit(url).netloc == origin
                response = await page.request.get(url)
                assert response.ok
                with Image.open(io.BytesIO(await response.body())) as image:
                    return image.size, image.convert("RGB").tobytes()

            sources = await cards.locator("img").evaluate_all("images => images.map(image => image.src)")
            assert len(set(sources)) == 2
            assert sorted([await pixels(src) for src in sources]) == expected
            await cards.first.get_by_test_id("project-reference-attach").click()
            await pw.expect(cards.first.get_by_test_id("project-reference-draft-position")).to_have_text("1")
            await pw.expect(page.locator('[data-testid="composer-capsule"]:not([data-loose])')).to_have_count(1)
            await page.evaluate("() => { window.__caEditor.selectNone(); }")
            await draft.fill("Use both cropped references.")
            async with page.expect_request(lambda req: req.method == "POST" and req.url.endswith("/send")) as sent:
                await draft.press("Enter")
            refs = (await sent.value).post_data_json["refs"]
            assert len(refs) == 2 and refs[0]["id"] == "loose:0"
            assert sorted([await pixels(ref["src"]) for ref in refs]) == expected
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()


@pytest.mark.parametrize("alias", [False, True], ids=["same-url", "legacy-alias"])
async def test_project_reference_and_linked_frame_keep_one_copy_of_original(app_url, mock_ws, local_agent, alias):
    originals = [_image(FILES[0], "#132b43", "#dbcbb2"), _image(FILES[1], "#f0e0bd", "#a84f2d")]
    if archive := os.environ.get("COMFYART_COMPOSER_ASSET_ORIGINALS"):
        paths = archive.split(os.pathsep)
        assert len(paths) == len(originals)
        for original, path in zip(originals, paths, strict=True):
            original["buffer"] = Path(path).read_bytes()
    sha = [hashlib.sha256(item["buffer"]).hexdigest() for item in originals]
    shots = os.environ.get("COMFYART_MARKETPLACE_REFERENCE_SHOTS")
    posts = []

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        browser_context = await browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
        origin = urlsplit(app_url).netloc
        await browser_context.route(
            "**/*",
            lambda route: route.continue_() if urlsplit(route.request.url).netloc == origin else route.abort(),
        )
        page = await browser_context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
        page.on("request", lambda request: posts.append(urlsplit(request.url).path) if request.method == "POST" else None)
        try:
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
            draft = page.locator(".ca-composer__input")
            await pw.expect(draft).to_be_visible()
            await page.locator('.ca-composer input[type="file"]').set_input_files(originals)
            panel = page.get_by_test_id("project-references")
            await pw.expect(panel).to_be_visible()
            cards = [panel.get_by_test_id("project-reference-card").filter(has_text=name) for name in FILES]
            await pw.expect(cards[0].get_by_test_id("project-reference-draft-position")).to_have_text("1")
            await pw.expect(cards[1].get_by_test_id("project-reference-draft-position")).to_have_text("2")
            await cards[0].get_by_test_id("project-reference-note").click()
            await cards[0].get_by_test_id("project-reference-note-input").fill(ROLE)
            await cards[0].get_by_test_id("project-reference-note-input").press("Enter")
            await pw.expect(cards[0].get_by_test_id("project-reference-note")).to_have_text(ROLE)
            await cards[1].get_by_test_id("project-reference-attach").click()
            await pw.expect(cards[1].get_by_test_id("project-reference-draft-position")).to_have_count(0)

            for card in cards:
                await card.get_by_test_id("project-reference-menu").click()
                await page.get_by_role("button", name="Place on canvas", exact=True).click()
            await pw.expect(page.locator('.tl-shape[data-shape-type="image"]')).to_have_count(2)
            frame_toggle = page.locator(".ca-composer__foot .ca-refbtn")
            await frame_toggle.click()
            await pw.expect(frame_toggle).to_have_attribute("data-on", "true")
            canvas = await page.evaluate("""({ note, alias }) => {
                const editor = window.__caEditor;
                const shapes = editor.getCurrentPageShapes();
                const frame = shapes.find(shape => shape.type === 'frame' && shape.meta.refFrame);
                const images = shapes.filter(shape => shape.type === 'image');
                const ordered = ['portrait.png', 'palette.png'].map(name => images.find(
                    shape => editor.getAsset(shape.props.assetId).props.src.includes(name)
                ).id);
                editor.reparentShapes(ordered, frame.id);
                const portrait = editor.getShape(ordered[0]);
                const asset = editor.getAsset(portrait.props.assetId);
                const originalSrc = asset.props.src;
                const query = new URL(originalSrc, location.origin).searchParams;
                const aliasSrc = '/api/view?' + new URLSearchParams({
                    type: query.get('type'), filename: query.get('filename'), subfolder: query.get('subfolder'),
                });
                if (alias) editor.updateAssets([{ ...asset, props: { ...asset.props, src: aliasSrc } }]);
                const palette = editor.getShape(ordered[1]);
                editor.createShape({
                    id: 'shape:linked-palette-copy', type: 'image', parentId: frame.id,
                    x: palette.x + 40, y: palette.y + 40, props: { ...palette.props },
                });
                editor.createShape({
                    type: 'ca-text', parentId: frame.id, x: 24, y: 290,
                    props: { w: 360, h: 48, text: note, size: 36 },
                });
                editor.selectNone();
                editor.zoomToFit();
                return { ordered, originalSrc, aliasSrc };
            }""", {"note": FRAME_NOTE, "alias": alias})
            linked_ids = canvas["ordered"]
            await pw.expect(frame_toggle.locator(".ca-refbtn__count")).to_have_text("4")
            await pw.expect(page.locator('[data-testid="composer-capsule"][data-loose]')).to_have_count(1)
            await page.evaluate("id => { window.__caEditor.setSelectedShapes([id]); }", linked_ids[0])
            await draft.fill("@portrait")
            await pw.expect(page.get_by_test_id("at-menu")).to_be_visible()
            canvas_chips = await page.locator('[data-testid="composer-capsule"]:not([data-loose])').count()
            alias_suggestions = await page.get_by_test_id("at-menu").locator('[data-at-group="project"]').get_by_role(
                "button", name=FILES[0], exact=True,
            ).count()
            if shots and alias:
                await page.screenshot(path=Path(shots) / "reference-alias-menu.png", animations="disabled",
                                      mask=[page.get_by_test_id("ws-balance")])
            await page.evaluate("() => { window.__caEditor.selectNone(); }")
            await draft.fill(DRAFT)
            if shots:
                screenshot_name = "reference-drawer-and-linked-frame-legacy-alias.png" if alias else "reference-drawer-and-linked-frame.png"
                await page.screenshot(path=Path(shots) / screenshot_name,
                                      animations="disabled", mask=[page.get_by_test_id("ws-balance")])
            async with page.expect_request(lambda request: request.method == "POST" and request.url.endswith("/send")) as sent:
                await draft.press("Enter")
            payload = (await sent.value).post_data_json
            refs = payload["refs"]
            payload_sha = []
            for ref in refs:
                original = await page.request.get(urljoin(app_url, ref["src"]))
                assert original.ok
                payload_sha.append(hashlib.sha256(await original.body()).hexdigest())
            receipt = {
                "fixture_original_sha256": sha,
                "sent_reference_sha256": payload_sha,
                "sent_refs": [{"id": ref["id"], "name": ref["name"], "notes": ref.get("notes")} for ref in refs],
                "linked_portrait_shape_sent_again": linked_ids[0] in [ref["id"] for ref in refs],
                "linked_portrait_url": canvas["aliasSrc"] if alias else canvas["originalSrc"],
                "portrait_canvas_chips_while_attached": canvas_chips,
                "portrait_suggestions_while_attached": alias_suggestions,
                "frame_context": next(line for line in payload["context"].splitlines() if line.startswith("[Linked reference frame")),
                "browser_upload_posts": posts.count("/api/upload/image"),
                "browser_explicit_send_posts": len([path for path in posts if path.endswith("/send")]),
                "supplier_quotes": len(mock_ws["quotes"]),
                "supplier_jobs": len(mock_ws["submits"]),
            }
            if shots:
                receipt_name = "attachment-legacy-alias-receipt.json" if alias else "attachment-receipt.json"
                Path(shots, receipt_name).write_text(json.dumps(receipt, indent=2) + "\n")
            assert payload_sha == sha
            assert canvas_chips == alias_suggestions == 0
            assert [ref["id"] for ref in refs] == ["loose:0", linked_ids[1]]
            assert refs[0]["notes"] == ROLE
            assert "Attached item 2 comes from it." in receipt["frame_context"]
            assert "Already attached reference items from it: 1." in receipt["frame_context"]
            assert FRAME_NOTE in receipt["frame_context"]
            assert receipt["browser_upload_posts"] == 2 and receipt["browser_explicit_send_posts"] == 1
            assert receipt["supplier_quotes"] == receipt["supplier_jobs"] == 0
        finally:
            await browser.close()


async def test_canvas_crops_reach_agent_as_distinct_pixels(app_url, mock_ws, local_agent):
    """Two windows on one asset must bind to their own visible pixels, even when mirrored."""
    from ComfyArt.api.bot_turns import resolve_loose_refs
    from test_a_class_fullapp_e2e_911 import _wait

    source = Image.new("RGB", (72, 88), "#124642")
    draw = ImageDraw.Draw(source)
    draw.rectangle((0, 0, 35, 54), fill="#ce5335")
    draw.ellipse((43, 5, 68, 30), fill="#efab55")
    data = io.BytesIO()
    source.save(data, "PNG")
    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.wait_for_function("!!window.__caEditor")
            upload = await page.request.post(urljoin(app_url, "/api/upload/image"), multipart={
                "image": {"name": "study.png", "mimeType": "image/png", "buffer": data.getvalue()},
            })
            url = "/api/view?filename=" + (await upload.json())["name"] + "&type=input"
            await page.evaluate("""src => {
              const ed = window.__caEditor, assetId = 'asset:study'
              ed.createAssets([{ id: assetId, typeName: 'asset', type: 'image', meta: {},
                props: { name: 'study.png', src, w: 72, h: 88, mimeType: 'image/png', isAnimated: false } }])
              for (const i of [0, 1]) {
                ed.createShape({ id: 'shape:crop' + i, type: 'image', x: i * 340, y: 0,
                  props: { assetId, w: 288, h: 440, flipX: !i, crop: { isCircle: !!i,
                    topLeft: { x: 0, y: 0 }, bottomRight: { x: .5, y: .625 } } } })
              }
              ed.select('shape:crop0', 'shape:crop1')
              ed.zoomToSelection({ animation: { duration: 0 } })
            }""", url)
            draft = page.locator(".ca-composer__input")
            await draft.fill("Compare these two cropped details.")
            async with page.expect_request("**/bot/chats/*/send") as sent:
                await draft.press("Enter")
            refs = (await sent.value).post_data_json["refs"]
            expected = [source.crop((36, 0, 72, 55)).transpose(Image.Transpose.FLIP_LEFT_RIGHT),
                        source.crop((0, 0, 36, 55))]
            for i, (ref, pixels) in enumerate(zip(refs, expected, strict=True)):
                response = await page.request.get(urljoin(app_url, ref["src"]))
                actual = Image.open(io.BytesIO(await response.body())).convert("RGBA")
                assert actual.size == pixels.size
                if i == 0:
                    assert actual.convert("RGB").tobytes() == pixels.tobytes()
                else:
                    assert actual.getpixel((0, 0))[3] == 0
                    assert actual.getpixel((18, 27)) == (*pixels.getpixel((18, 27)), 255)
            # The chat attachment must survive later edits to the original canvas shape.
            await page.evaluate("() => { window.__caEditor.updateShape({ id: 'shape:crop0', type: 'image', props: { crop: null } }) }")
            ids = [ref["id"] for ref in refs]
            assert ids == ["loose:0", "loose:1"]
            chat = await _wait(lambda: local_agent[1]["chat"], timeout=5)
            assert resolve_loose_refs({"refs": ids}, chat)["refs"] == [ref["src"] for ref in refs]
            assert not mock_ws["submits"]
        finally:
            await browser.close()


async def test_canvas_rotation_sends_clockwise_pixels_and_keeps_original(app_url, mock_ws, local_agent):
    source = Image.new("RGBA", (7, 4))
    source.putdata([(32 * x, 64 * y, 13 * (x + y), 255) for y in range(4) for x in range(7)])
    data = io.BytesIO()
    source.save(data, "PNG")

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.wait_for_function("!!window.__caEditor")
            upload = await page.request.post(urljoin(app_url, "/api/upload/image"), multipart={
                "image": {"name": "rotation-study.png", "mimeType": "image/png", "buffer": data.getvalue()},
            })
            assert upload.ok
            src = "/api/view?filename=" + (await upload.json())["name"] + "&type=input"
            await page.evaluate("""src => {
                const editor = window.__caEditor;
                const assetId = 'asset:rotation-study';
                editor.createAssets([{ id: assetId, typeName: 'asset', type: 'image', meta: {},
                    props: { name: 'rotation-study.png', src, w: 7, h: 4, mimeType: 'image/png', isAnimated: false }
                }]);
                const props = { assetId, w: 140, h: 80 };
                editor.createShapes([
                    { id: 'shape:rotated-study', type: 'image', x: 80, y: 0, rotation: Math.PI / 2, props },
                    { id: 'shape:original-study', type: 'image', x: 180, y: 0, rotation: 0, props },
                ]);
                editor.select('shape:rotated-study', 'shape:original-study');
                editor.zoomToSelection({ animation: { duration: 0 } });
            }""", src)
            draft = page.locator(".ca-composer__input")
            await draft.fill("Compare these two orientations.")
            async with page.expect_request("**/bot/chats/*/send") as sent:
                await draft.press("Enter")
            request = await sent.value
            refs = request.post_data_json["refs"]
            assert [ref["id"] for ref in refs] == ["loose:0", "shape:original-study"]
            expected = [source.transpose(Image.Transpose.ROTATE_270), source]
            for ref, pixels in zip(refs, expected, strict=True):
                response = await page.request.get(urljoin(app_url, ref["src"]))
                assert response.ok
                with Image.open(io.BytesIO(await response.body())) as image:
                    assert image.size == pixels.size
                    assert image.convert("RGBA").tobytes() == pixels.tobytes()
            response = await request.response()
            assert response is not None and response.ok
            await response.finished()
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
