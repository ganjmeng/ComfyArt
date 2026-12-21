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


@pytest.mark.skipif(not (Path(__file__).parents[1] / "dist/index.html").is_file(), reason="needs built dist/")
async def test_upscale_uses_native_pixels_of_middle_crop(app_url, mock_ws, fresh_user_dir):
    import re

    model = "google/nano-banana-3/upscale"
    filename = "upscale-triptych.png"
    left, middle, right = "#9b3f6d", "#26776a", "#e2ad47"
    sheet = Image.new("RGB", (2400, 800), left)
    draw = ImageDraw.Draw(sheet)
    draw.rectangle((800, 0, 1599, 799), fill=middle)
    draw.rectangle((1600, 0, 2399, 799), fill=right)
    draw.polygon([(878, 114), (1193, 280), (976, 638)], fill=left)
    draw.rectangle((1326, 472, 1508, 550), fill=right)
    sheet.save(fresh_user_dir / "input" / filename)
    expected = sheet.crop((800, 0, 1600, 800))
    mock_ws["capture_uploads"] = {}

    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page()
            await page.route(re.compile(r"^https?://(?!127\.0\.0\.1:)"), lambda route: route.abort())
            await page.add_init_script("localStorage.setItem('comfyart.e2e', '1')")
            await page.goto(app_url + "?project=upscale-middle-crop&new=1")
            await page.wait_for_function("() => window.__comfyartE2E?.listed().length")

            async def command(name, **args):
                response = await page.evaluate(
                    "([name, args]) => window.__comfyartE2E.command(name, args)", [name, args]
                )
                assert response["ok"], response
                return response["result"]

            frame = await command("create_frame", width=400, height=300)
            panel = await command(
                "place_image", id="loose:0", frame=frame["id"], x=0, y=0, width=200, height=200,
                _attached_image=f"/api/view?filename={filename}&type=input",
                crop=dict(left=1 / 3, top=0, right=2 / 3, bottom=1),
            )
            await command("upscale_image", id=panel["id"], model=model, factor=2, resolution="2k")

            [(endpoint, payload)] = mock_ws["submits"]
            assert (endpoint, payload["resolution"]) == (model, "2k")
            upload = mock_ws["capture_uploads"][payload["image"].rsplit("/", 1)[-1]]
            with Image.open(io.BytesIO(upload)) as actual:
                assert actual.size == expected.size
                assert actual.convert("RGB").tobytes() == expected.tobytes()
        finally:
            await browser.close()


@pytest.mark.skipif(not (Path(__file__).parents[1] / "dist/index.html").is_file(), reason="needs built dist/")
async def test_upscale_checks_rotated_pixel_bounds_and_submits_rotated_input(app_url, mock_ws, fresh_user_dir):
    import re

    filename = "upscale-rotated.png"
    Image.new("RGB", (900, 700), "#26776a").save(fresh_user_dir / "input" / filename)
    mock_ws["capture_uploads"] = {}

    async with pw.async_playwright() as p:
        browser = await _launch(p)
        try:
            page = await browser.new_page()
            await page.route(re.compile(r"^https?://(?!127\.0\.0\.1:)"), lambda route: route.abort())
            await page.add_init_script("localStorage.setItem('comfyart.e2e', '1')")
            await page.goto(app_url + "?project=upscale-rotated&new=1")
            await page.wait_for_function("() => window.__comfyartE2E?.listed().length")

            async def command(name, **args):
                return await page.evaluate(
                    "([name, args]) => window.__comfyartE2E.command(name, args)", [name, args]
                )

            frame = await command("create_frame", width=1400, height=1400)
            assert frame["ok"], frame
            image = await command(
                "place_image", id="loose:0", frame=frame["result"]["id"], x=500, y=0,
                width=900, height=700, crop=dict(left=0, top=0, right=1, bottom=1),
                _attached_image=f"/api/view?filename={filename}&type=input",
            )
            assert image["ok"], image
            image_id = image["result"]["id"]
            rotated = await command("update_shapes", updates=[dict(id=image_id, rotation=45)])
            assert rotated["ok"], rotated

            model = "google/nano-banana-3/upscale"
            args = dict(id=image_id, model=model, factor=2)
            rejected = await command("upscale_image", resolution="2k", **args)
            assert not rejected["ok"], rejected
            assert all(part in rejected["error"].lower() for part in ("1132", "2k", "4k")), rejected
            assert mock_ws["submits"] == []

            accepted = await command("upscale_image", resolution="4k", **args)
            assert accepted["ok"], accepted
            [(endpoint, payload)] = mock_ws["submits"]
            assert (endpoint, payload["resolution"]) == (model, "4k")
            upload = mock_ws["capture_uploads"][payload["image"].rsplit("/", 1)[-1]]
            with Image.open(io.BytesIO(upload)) as actual:
                assert actual.size == (1132, 1132)
                rgba = actual.convert("RGBA")
                assert rgba.getpixel((0, 0))[3] == 0
                assert rgba.getpixel((566, 566)) == (38, 119, 106, 255)
        finally:
            await browser.close()
