"""Project references occupy distinct canvas positions only when explicitly placed."""

import hashlib
import io
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

import pytest
from PIL import Image, ImageDraw

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401


def _controls():
    controls = []
    for name, fmt, bg, fg in (
        ("composition.png", "PNG", "#263966", "#ecb452"),
        ("color.jpg", "JPEG", "#a55640", "#edddbc"),
    ):
        image = Image.new("RGB", (192, 242), bg)
        draw = ImageDraw.Draw(image)
        if name == "composition.png":
            draw.ellipse((36, 53, 154, 171), fill=fg)
            draw.rectangle((92, 125, 163, 197), fill=bg)
        else:
            draw.polygon([(96, 45), (159, 170), (33, 170)], fill=fg)
            draw.rectangle((33, 184, 159, 193), fill=fg)
        output = io.BytesIO()
        image.save(output, fmt)
        controls.append({"name": name, "mimeType": Image.MIME[fmt], "buffer": output.getvalue()})
    return controls


_SNAPSHOT = """() => {
    const editor = window.__caEditor;
    return editor.getCurrentPageShapes().filter(shape => shape.type === 'image').map(shape => {
        const bounds = editor.getShapePageBounds(shape.id);
        const asset = editor.getAsset(shape.props.assetId);
        const hit = editor.getShapeAtPoint(bounds.center, { hitInside: true });
        return {
            id: shape.id, asset: asset.id, src: asset.props.src, mimeType: asset.props.mimeType, hit: hit?.id,
            bounds: [bounds.minX, bounds.minY, bounds.maxX, bounds.maxY],
        };
    });
}"""


async def test_equal_references_can_be_explicitly_placed_and_selected(app_url, mock_ws):
    references = _controls()
    evidence = os.environ.get("COMFYART_EXPLICIT_REFERENCE_CANVAS_SHOTS")
    requests = []

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
            origin = urlsplit(app_url).netloc
            await context.route(
                "**/*", lambda route: route.continue_()
                if urlsplit(route.request.url).netloc == origin else route.abort(),
            )
            page = await context.new_page()
            page.set_default_timeout(10000)
            await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
            page.on("request", lambda request: requests.append((request.method, urlsplit(request.url).path)))
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.locator(".tl-canvas").wait_for()

            toggle = page.get_by_test_id("project-reference-toggle")
            await toggle.click()
            shelf = page.get_by_test_id("project-references")
            cards = shelf.get_by_test_id("project-reference-card")
            await shelf.get_by_test_id("project-reference-file").set_input_files(references)
            await pw.expect(cards).to_have_count(2)
            await page.route("**/comfyart/llm/complete", lambda route: route.fulfill(json={"text": "Study"}))
            for label in ("Style Analysis", "Composition Analysis"):
                await cards.first.get_by_test_id("project-reference-menu").click()
                async with page.expect_request("**/comfyart/llm/complete") as sent:
                    await page.get_by_role("button", name=label, exact=True).click()
                body = (await sent.value).post_data_json
                assert body["lang"] == "en" and "English" in body["text"]
                await pw.expect(cards.first.get_by_test_id("project-reference-note")).to_contain_text(label)
            for reference in references:
                card = cards.filter(has_text=reference["name"])
                await card.get_by_test_id("project-reference-attach").click()
            chips = page.locator('[data-testid="composer-capsule"][data-loose]').get_by_test_id("user-ref-chip")
            await pw.expect(chips).to_have_text(["image-1", "image-2"])
            assert await page.evaluate(_SNAPSHOT) == []
            viewport_center = await page.evaluate("() => window.__caEditor.getViewportPageBounds().center.toJson()")

            images = page.locator('.tl-shape[data-shape-type="image"]')
            for count, reference in enumerate(references, start=1):
                card = cards.filter(has_text=reference["name"])
                await card.get_by_test_id("project-reference-menu").click()
                async with page.expect_response(
                    lambda response: response.request.method == "PUT" and "/projects/" in response.url
                ) as written:
                    await page.get_by_role("button", name="Place on canvas", exact=True).click()
                    await pw.expect(images).to_have_count(count)
                assert (await written.value).ok
            await pw.expect(chips).to_have_text(["image-1", "image-2"])

            await page.reload()
            await page.locator(".tl-canvas").wait_for()
            if not await shelf.is_visible():
                await toggle.click()
            await pw.expect(cards).to_have_count(2)
            await pw.expect(images).to_have_count(2)
            placed = await page.evaluate(_SNAPSHOT)
            assert requests.count(("POST", "/api/upload/image")) == 2
            assert not any(method == "POST" and path.endswith("/send") for method, path in requests)
            assert mock_ws["quotes"] == [] and mock_ws["submits"] == []

            original_hashes = []
            by_name = {parse_qs(urlsplit(shape["src"]).query)["filename"][0]: shape for shape in placed}
            ordered = []
            for reference in references:
                shape = by_name[reference["name"]]
                assert shape["mimeType"] == reference["mimeType"]
                response = await page.request.get(urljoin(page.url, shape["src"]))
                assert response.ok and await response.body() == reference["buffer"]
                original_hashes.append(hashlib.sha256(reference["buffer"]).hexdigest())
                ordered.append(shape)
            first, second = ordered
            assert first["asset"] != second["asset"]
            left, top, right, bottom = first["bounds"]
            assert (left + right) / 2 == pytest.approx(viewport_center["x"])
            assert (top + bottom) / 2 == pytest.approx(viewport_center["y"])
            gap = second["bounds"][0] - first["bounds"][2]
            if evidence:
                output = Path(evidence)
                await page.screenshot(path=output / "canvas.png", animations="disabled")
                (output / "placement.json").write_text(json.dumps({
                    "reference_file_names": [ref["name"] for ref in references],
                    "reference_content_sha256": original_hashes,
                    "canvas_bounds": [shape["bounds"] for shape in ordered],
                    "horizontal_gap_px": gap,
                    "unique_center_hits": sum(shape["hit"] == shape["id"] for shape in ordered),
                    "reopened": True,
                    "canvas_images_after_attach": 0,
                    "local_uploads": 2,
                    "supplier_quotes": 0,
                    "supplier_submits": 0,
                }, indent=2) + "\n")
            assert gap >= 40
            for shape in ordered:
                assert shape["hit"] == shape["id"]
                target = images.and_(page.locator(f'[data-shape-id="{shape["id"]}"]'))
                await pw.expect(target).to_be_in_viewport()
                box = await target.bounding_box()
                assert box is not None
                await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                await page.wait_for_function(
                    "id => window.__caEditor.getSelectedShapeIds().length === 1 && window.__caEditor.getSelectedShapeIds()[0] === id",
                    arg=shape["id"],
                )
        finally:
            await browser.close()


async def test_same_source_canvas_references_keep_roles_after_base(app_url, mock_ws):
    model = "alibaba/qwen-image-3.0/text-to-image"
    payloads = []

    async def capture(route):
        payloads.append(route.request.post_data_json["inputs"])
        await route.fulfill(status=400, json={"error": "Offline inspection only"})

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            context = await browser.new_context(service_workers="block")
            origin = urlsplit(app_url).netloc
            await context.route(
                "**/*", lambda route: route.continue_()
                if urlsplit(route.request.url).netloc == origin else route.abort(),
            )
            page = await context.new_page()
            png = _controls()[0]["buffer"]
            await page.route("**/api/view?filename=role-*.png&type=input",
                             lambda route: route.fulfill(body=png, content_type="image/png"))
            await page.route("**/comfyart/wavespeed/run*", capture)
            await page.add_init_script("localStorage.setItem('comfyart.e2e','1')")
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.locator(".tl-canvas").wait_for()
            await page.wait_for_function(
                "model => window.__comfyartE2E?.listed().includes(model)", arg=model,
            )
            await page.evaluate("""() => {
                const editor = window.__caEditor;
                editor.createAssets(['base', 'ref'].map(name => ({
                    id: 'asset:role-' + name, typeName: 'asset', type: 'image', meta: {},
                    props: { name, src: '/api/view?filename=role-' + name + '.png&type=input',
                             w: 192, h: 242, mimeType: 'image/png', isAnimated: false },
                })));
                editor.createShapes(['base', 'color', 'style'].map((name, index) => ({
                    id: 'shape:role-' + name, type: 'image', x: index * 220, y: 0,
                    props: { assetId: index === 0 ? 'asset:role-base' : 'asset:role-ref', w: 192, h: 242 },
                })));
                window.__comfyartE2E.setPrefs({ auto: true, enabled: [] });
            }""")
            for extra in ({"ref_modes": ["canny", "style"]},
                          {"base": "shape:role-base", "ref_modes": ["depth", "pose"]}):
                error = await page.evaluate("""async args => {
                    try { return (await window.__comfyartE2E.command('generate_image', args)).error }
                    catch (e) { return String(e) }
                }""", {"model": model, "prompt": "Mixed guides",
                       "refs": ["shape:role-color", "shape:role-style"], **extra})
                assert ("Structure guides" in error or "结构控制" in error) and not payloads
            result = await page.evaluate(
                "args => window.__comfyartE2E.command('generate_image', args)",
                {"model": model, "edit_model": "openai/gpt-image-2.6-sunburst/edit",
                 "prompt": "Reference role rehearsal", "base": "shape:role-base",
                 "refs": ["shape:role-color", "shape:role-style"], "ref_modes": ["color", "style"]},
            )
            assert len(payloads) == 1, result
            body = payloads[0]
            assert body["feature"] == "image_edit"
            assert body["images"] == ["role-base.png [input]", "role-ref.png [input]", "role-ref.png [input]"]
            assert body.get("prep") == [None, "color", None]
            assert "color palette of image 2" in body["prompt"]
            assert "rendering of image 3" in body["prompt"]
            assert "image 1" not in body["prompt"]
            assert mock_ws["quotes"] == [] and mock_ws["submits"] == []
        finally:
            await browser.close()
