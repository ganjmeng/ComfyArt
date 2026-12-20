"""Offline edit_image regression on two panels of a single image asset."""
import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from test_e2e_953_studio_quote import _launch, app_url, mock_ws, pw  # noqa: F401


@pytest.mark.skipif(not (Path(__file__).parents[1] / "dist/index.html").is_file(), reason="needs built dist/")
async def test_edit_uses_selected_panel(app_url, mock_ws, fresh_user_dir):
    sheet = Image.new("RGB", (768, 256), "#efdfbf")
    draw = ImageDraw.Draw(sheet)
    draw.rectangle((384, 0, 767, 255), fill="#15433e")
    draw.ellipse((46, 46, 209, 209), fill="#ce512d")
    draw.polygon([(464, 202), (554, 53), (681, 202)], fill="#efdfbf")
    sheet.save(fresh_user_dir / "input/panels.png")
    mock_ws["capture_uploads"] = {}
    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.e2e', '1')")
            await page.goto(app_url + "?project=visible-edit&new=1")
            await page.wait_for_function("() => window.__comfyartE2E?.listed().length")

            async def command(name, **args):
                r = await page.evaluate("([n,a]) => window.__comfyartE2E.command(n,a)", [name, args])
                assert r["ok"], r
                return r["result"]

            frame = await command("create_frame", width=600, height=180)
            ids = []
            for i in range(2):
                panel = await command("place_image", id="loose:0", frame=frame["id"], x=i * 240, y=0,
                                      width=192, height=128, _attached_image="/api/view?filename=panels.png&type=input",
                                      crop=dict(left=i / 2, top=0, right=(i + 1) / 2, bottom=1))
                ids.append(panel["id"])
                await command("edit_image", id=panel["id"], model="google/nano-banana-3/edit",
                              prompt="Add a subtle paper texture.")
            # A second selected crop has its own role, even with the same underlying URL.
            await command("style_transfer", id=ids[1], ref=ids[0], style="gouache")
            assert len(mock_ws["submits"]) == 3

            def assert_panel(url, index):
                data = mock_ws["capture_uploads"][url.rsplit("/", 1)[-1]]
                expected = sheet.crop((index * 384, 0, (index + 1) * 384, 256))
                with Image.open(io.BytesIO(data)) as uploaded:
                    assert uploaded.size == expected.size
                    assert uploaded.convert("RGB").tobytes() == expected.tobytes()

            for i, (model, payload) in enumerate(mock_ws["submits"][:2]):
                assert model == "google/nano-banana-3/edit"
                url, = payload["images"]
                assert_panel(url, i)
            content, style = mock_ws["submits"][2][1]["images"]
            assert_panel(content, 1)
            assert_panel(style, 0)
        finally:
            await browser.close()
