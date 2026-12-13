"""Real Chromium #1268. Extend the #1217 explicit placement and project reopen checks to a JPEG."""
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401

OUT = Path(os.environ["JPEG_OUT"])
SRC = Path(os.environ["JPEG_SRC"])
SHA = "395aae432cfebaedbf8677feb87cdaad4e2966de45d6aebc28ae2534fa3b7a75"

READ_IMAGES = """() => {
    const editor = window.__caEditor;
    return editor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => {
        const b = editor.getShapePageBounds(s.id);
        const asset = editor.getAsset(s.props.assetId);
        return {
            id: s.id, asset: asset.id, src: asset.props.src, name: asset.props.name,
            mimeType: asset.props.mimeType, isAnimated: asset.props.isAnimated,
            natural: [asset.props.w, asset.props.h], display: [b.width, b.height],
            center_hit: editor.getShapeAtPoint(b.center, {hitInside:true})?.id === s.id,
        };
    });
}"""


async def test_jpeg_reference_placement_and_project_reopen(app_url, mock_ws):
    source = SRC.read_bytes()
    assert hashlib.sha256(source).hexdigest() == SHA
    origin = urlsplit(app_url).netloc
    assert urlsplit(app_url).hostname in ("127.0.0.1", "localhost", "::1")
    receipt = dict(original_sha256=SHA, original_bytes=len(source), filename=SRC.name)
    requests = []
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium",
            args=["--disable-dev-shm-usage", "--disable-background-networking"])
        receipt["chromium"] = browser.version
        try:
            context = await browser.new_context(viewport={"width":1440,"height":900}, service_workers="block")
            await context.route("**/*", lambda r: r.continue_() if urlsplit(r.request.url).netloc == origin else r.abort())
            page = await context.new_page()
            page.on("request", lambda r: requests.append((r.method,urlsplit(r.url).path)))
            await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
            page.set_default_timeout(12000)
            await page.goto(app_url)
            await page.get_by_test_id("rail-new").click()
            await page.locator(".tl-canvas").wait_for()
            toggle = page.get_by_test_id("project-reference-toggle")
            await toggle.click()
            shelf = page.get_by_test_id("project-references")
            cards = shelf.get_by_test_id("project-reference-card")
            await shelf.get_by_test_id("project-reference-file").set_input_files(str(SRC))
            await pw.expect(cards).to_have_count(1)
            await cards.get_by_test_id("project-reference-attach").click()
            chips = page.locator('[data-testid="composer-capsule"][data-loose]').get_by_test_id("user-ref-chip")
            await pw.expect(chips).to_have_text(["image-1"])
            receipt["canvas_images_after_attach"] = len(await page.evaluate(READ_IMAGES))
            assert receipt["canvas_images_after_attach"] == 0
            await page.evaluate("document.fonts.ready")
            await page.screenshot(path=OUT/"prepared.png", animations="disabled")
            images = page.locator('.tl-shape[data-shape-type="image"]')
            await cards.get_by_test_id("project-reference-menu").click()
            async with page.expect_response(lambda r: r.request.method == "PUT" and "/projects/" in r.url) as saved:
                await page.get_by_role("button", name="Place on canvas", exact=True).click()
                await pw.expect(images).to_have_count(1)
            assert (await saved.value).ok
            for stage in ("placed", "reopened"):
                if stage == "reopened":
                    await page.reload()
                    await page.locator(".tl-canvas").wait_for()
                    if not await shelf.is_visible():
                        await toggle.click()
                await pw.expect(cards).to_have_count(1)
                await pw.expect(images).to_have_count(1)
                await pw.expect(images).to_be_in_viewport(ratio=0.99)
                [shape] = await page.evaluate(READ_IMAGES)
                receipt[stage] = shape
                url = urljoin(page.url,shape["src"])
                assert urlsplit(url).netloc == origin
                response = await page.request.get(url, max_redirects=0)
                assert response.ok
                data = await response.body()
                shape.update(http_type=response.headers["content-type"], bytes=len(data),
                             sha256=hashlib.sha256(data).hexdigest(), exact_bytes=data==source)
                await page.evaluate("document.fonts.ready")
                await page.wait_for_timeout(500)
                await page.screenshot(path=OUT/(stage+".png"), animations="disabled")
            await images.click()
            await page.wait_for_function("id=>window.__caEditor.getSelectedShapeIds()[0]===id",arg=shape["id"])
            receipt["reopened_selected"] = True
            receipt["local_uploads"] = requests.count(("POST","/api/upload/image"))
            receipt["sends"] = sum(m=="POST" and path.endswith("/send") for m,path in requests)
            receipt["supplier_quotes"] = len(mock_ws["quotes"])
            receipt["supplier_submits"] = len(mock_ws["submits"])
            assert receipt["local_uploads"] == 1 and receipt["sends"] == 0
            assert receipt["supplier_quotes"] == receipt["supplier_submits"] == 0
            assert receipt["placed"]["id"] == receipt["reopened"]["id"]
            assert receipt["placed"]["asset"] == receipt["reopened"]["asset"]
            stages = [receipt["placed"], receipt["reopened"]]
            for shape in stages:
                assert shape["name"] == SRC.name and shape["natural"] == [2400,1800]
                assert shape["display"] == [400,300] and shape["center_hit"]
                assert shape["exact_bytes"] and shape["sha256"] == SHA
                assert shape["http_type"].split(";")[0] == "image/jpeg" and not shape["isAnimated"]
            assert [s["mimeType"] for s in stages] == ["image/jpeg", "image/jpeg"]
        finally:
            (OUT/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
            await browser.close()
