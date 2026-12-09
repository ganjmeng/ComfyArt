"""Local image upload and download helpers from the prior precision replay."""

from urllib.parse import urljoin, urlsplit


async def raw_download(page, url):
    absolute = urljoin(page.url, url)
    assert urlsplit(absolute).hostname == "127.0.0.1"
    response = await page.request.get(absolute, max_redirects=0)
    assert response.ok
    return await response.body()


async def upload_original(page, filename, material, x):
    older = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().map(shape => shape.id)""")
    await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files({
        "name": filename, "mimeType": "image/png", "buffer": material,
    })
    image = await (await page.wait_for_function(r"""older => {
        const editor = window.__caEditor;
        return editor.getCurrentPageShapes().find(shape => shape.type === "image" && !older.includes(shape.id) &&
            /\/view[?]/.test(editor.getAsset(shape.props.assetId)?.props.src || ""));
    }""", arg=older, timeout=20000)).json_value()
    await page.evaluate("""({id, x}) => { window.__caEditor.updateShape({id, type:"image", x, y:0}); }""",
                        {"id": image["id"], "x": x})
    rel = await page.evaluate("assetId => window.__caEditor.getAsset(assetId).props.src", image["props"]["assetId"])
    assert await raw_download(page, rel) == material
    return image["id"]
