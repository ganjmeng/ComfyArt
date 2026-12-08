"""Touch Fit Selection and download real archived B/C boards on the joined dist."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageChops, ImageStat
from playwright.async_api import async_playwright

from test_complete_palette import capture
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_native_mobile import app_canvas, position
import test_native_export_edges as raster


TOUCH_SOURCE = "bacdfb86f78634d35a1defadcb943c8a8fb809f2"
EXPORT_SOURCE = "ac1b75ccd049c37559d6a82a77e1c9b91540fd23"
SIZE = (2560, 1440)


def git(*arguments):
    return subprocess.check_output(["git", *arguments], text=True).splitlines()


async def verify_source(page, app_url, frame, original_path, expected):
    png, children = await capture(page, frame)
    [source] = [obj for obj in children if obj["type"] == "image"]
    ref = urljoin(app_url, source["src"])
    assert urlsplit(ref).netloc == urlsplit(app_url).netloc
    response = await page.request.get(ref, max_redirects=0)
    assert response.ok
    byte_data = await response.body()
    assert byte_data == original_path.read_bytes()
    assert sha256(byte_data).hexdigest() == expected
    assert (source["x"], source["y"], source["width"], source["height"]) == (0, 0, *SIZE)
    return png, children


async def select_board(page, title, frame):
    await page.locator(".ca-tools").get_by_title("图层", exact=True).tap(timeout=5000)
    row = page.locator(".ca-layer").filter(has=page.get_by_text(title, exact=True))
    await row.tap(timeout=5000)
    assert await row.get_attribute("data-on") == "true"
    await page.locator(".ca-side").get_by_title("关闭", exact=True).tap(timeout=5000)
    selection = await position(page, frame)
    assert selection["selected"] == [frame]
    return selection


async def export_touch(page, format_label, stamp, out, scratch):
    if format_label == "PNG":
        export = page.locator(".ca-toolbar--frame").get_by_title("导出画板", exact=True)
    else:
        export = page.locator(".ca-top").get_by_role("button", name="导出", exact=True)
    await export.scroll_into_view_if_needed(timeout=5000)
    await export.tap(timeout=5000)
    dialog = page.locator(".ca-modal__card")
    await dialog.get_by_text("导出选项", exact=True).wait_for(timeout=8000)
    assert await dialog.get_by_text("导出选中的 1 个元素", exact=True).is_visible()
    choice = dialog.get_by_role("button", name=format_label, exact=True)
    await choice.tap(timeout=5000)
    assert await choice.get_attribute("data-on") == "true"
    scale = dialog.get_by_role("button", name="1x", exact=True)
    await scale.tap(timeout=5000)
    assert await scale.get_attribute("data-on") == "true"
    await page.screenshot(path=out / f"{stamp}-{format_label.lower()}-options.jpg", quality=86)
    async with page.expect_download(timeout=15000) as event:
        await dialog.get_by_role("button", name="导出", exact=True).tap(timeout=5000)
    item = await event.value
    suffix = format_label.lower()
    target = scratch / f"{stamp}.{suffix}"
    target.write_bytes((await item.path()).read_bytes())
    await dialog.wait_for(state="hidden", timeout=6000)
    assert item.suggested_filename.lower().endswith(f".{suffix}")
    return target


async def test_actual_board_touch_fit_and_single_scale(app_url, mock_ws, tmp_path, monkeypatch):
    import folder_paths

    out = Path(os.environ["YEBAI_ARTIFACTS"])
    work = Path(os.environ["YEBAI_PAID_ORIGINALS"])
    seed_path = Path(os.environ["YEBAI_EDITABLE_SEED"])
    layout = json.loads(Path(os.environ["YEBAI_SWATCH_LAYOUT"]).read_text())
    saved = (seed_path / "reopened-editable-project.json").read_bytes()
    measured = (seed_path / "receipt.json").read_bytes()
    assert sha256(saved).hexdigest() == "c8c4ff10960a3e1abf99aa1ffe83fb8d222b4bc1f78525598a5e0a871b40b71b"
    assert sha256(measured).hexdigest() == "b5479384fd4e28ef90eb512c02c23644df693626932870099c9e757138cb8021"
    previous = json.loads(measured)
    assert previous["direction_options"]["selected"] == [] and previous["direction_options"]["submit_disabled"]
    wave_output = Path(folder_paths.STATE["base"]) / "output" / "wavespeed"
    wave_output.mkdir(exist_ok=True)
    specs = {row["direction"]: row for row in layout["boards"]}
    for index, spec in enumerate(specs.values(), start=1):
        source = work / spec["file"]
        assert sha256(source.read_bytes()).hexdigest() == spec["sha256"]
        (wave_output / f"ws_task{index}_0.png").symlink_to(source)

    head, tree, dist = git("rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist")
    zoom_blob, original_zoom_blob = git("rev-parse", "HEAD:src/ui/Zoom.tsx", f"{TOUCH_SOURCE}:src/ui/Zoom.tsx")
    export_blob, original_export_blob = git("rev-parse", "HEAD:src/ui/ExportDialog.tsx", f"{EXPORT_SOURCE}:src/ui/ExportDialog.tsx")
    assert zoom_blob == original_zoom_blob and export_blob == original_export_blob
    assert git("rev-parse", "HEAD^") == [EXPORT_SOURCE]
    assert git("diff", "--name-only", EXPORT_SOURCE, "HEAD", "--", "src", "tests") == ["src/ui/Zoom.tsx"]

    records = {}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        for role, width in (("B", 320), ("C", 390)):
            stamp = f"{role.lower()}-{width}"
            spec = specs[role]
            scratch = tmp_path / stamp
            scratch.mkdir()
            monkeypatch.setattr(raster, "OUT", scratch)
            context = await browser.new_context(locale="zh-CN", viewport={"width": width, "height": 760},
                                                has_touch=True, is_mobile=True, device_scale_factor=1,
                                                accept_downloads=True)
            await context.add_init_script("localStorage.setItem('comfyart.e2e','1');localStorage.setItem('comfyart.lang','zh')")
            project = f"yebai-joined-export-{stamp}"
            api = urljoin(app_url, f"/api/comfyart/projects/{project}")
            created = await context.request.put(api, data={"name": "野白色板导出回放", "snapshot": json.loads(saved)})
            assert created.ok
            actions = []
            context.on("request", lambda req: actions.append(urlsplit(req.url).path) if any(
                part in urlsplit(req.url).path for part in ("/wavespeed/run", "/wavespeed/upload", "/upload/image", "/bot/confirm", "/bot/answer")
            ) else None)
            page = await context.new_page()
            frame = previous["boards"][role]["frame_id"]
            await app_canvas(page, urljoin(app_url, f"?project={project}"), [frame])
            state = await page.evaluate("""() => ({width:innerWidth, height:innerHeight, dpr:devicePixelRatio,
                                                      touch:navigator.maxTouchPoints, visible:document.visibilityState})""")
            assert state == {"width": width, "height": 760, "dpr": 1, "touch": state["touch"], "visible": "visible"}
            assert state["touch"] > 0
            chat = page.get_by_title("收起对话区", exact=True)
            if await chat.is_visible():
                await chat.tap()
            await page.wait_for_function("document.querySelector('.ca-main').checkVisibility({visibilityProperty:true})")
            await page.evaluate("document.fonts.ready")
            raw_path = work / spec["file"]
            before, shapes = await verify_source(page, app_url, frame, raw_path, spec["sha256"])
            archived_board_sha = previous["boards"][role]["after_reopen_png_sha256"]
            board_sha = sha256(before).hexdigest()
            with Image.open(BytesIO(before)) as native, Image.open(raw_path) as source_png:
                assert native.size == source_png.size == SIZE
                diff_bounds = ImageChops.difference(native.convert("RGB"), source_png.convert("RGB")).getbbox()
            rect = layout["footer"]
            l, t, r, b = diff_bounds
            assert l >= rect["left"] and t >= rect["top"] and r <= rect["right"] and b <= rect["bottom"], diff_bounds

            title = f"{role} · {spec['label']}"
            start = await select_board(page, title, frame)
            await page.locator(".ca-zoom__btn").tap(timeout=5000)
            fit = page.locator(".ca-menu__item").filter(has=page.get_by_text("适应选中", exact=True))
            assert await fit.is_enabled()
            await page.screenshot(path=out / f"{stamp}-fit-menu.jpg", quality=86)
            await fit.tap(timeout=5000)
            await fit.wait_for(state="hidden", timeout=5000)
            await page.wait_for_timeout(350)
            focused = await position(page, frame)
            left, top, right, bottom = focused["screen"]
            assert 0 <= left < right <= width and 0 <= top < bottom <= 760
            assert focused["selected"] == [frame] and focused["zoom"] > start["zoom"]
            assert abs((left + right) / 2 - width / 2) < 2
            await page.screenshot(path=out / f"{stamp}-fitted-board.jpg", quality=89)

            files = {}
            raster_paths = {}
            reselected = []
            for kind in ("PNG", "JPG", "PDF"):
                if (await position(page, frame))["selected"] != [frame]:
                    await select_board(page, title, frame)
                    reselected.append(kind)
                raster_paths[kind] = await export_touch(page, kind, stamp, out, scratch)
            for kind in ("PNG", "JPG"):
                path = raster_paths[kind]
                data = path.read_bytes()
                info = raster.pixels(path)
                assert info["dimensions"] == list(SIZE)
                assert info["format"] == ("JPEG" if kind == "JPG" else "PNG")
                with Image.open(BytesIO(before)) as native, Image.open(path) as downloaded:
                    diff = ImageChops.difference(native.convert("RGB"), downloaded.convert("RGB"))
                    if kind == "PNG":
                        assert diff.getbbox() is None
                    else:
                        mean = ImageStat.Stat(diff).mean
                        assert max(mean) < 6
                        info["mean_abs_rgb_error"] = mean
                files[kind] = {**info, **raster.file_info(data)}

            pdf = raster.pdf_info(raster_paths["PDF"])
            assert pdf["media_box_points"] == pdf["xobject_dictionary_pixels"] == list(SIZE)
            assert pdf["embedded_jpeg"]["dimensions"] == pdf["poppler_render_72dpi"]["dimensions"] == list(SIZE)
            assert pdf["embedded_jpeg"]["sha256"] == files["JPG"]["sha256"]
            files["PDF"] = pdf
            with Image.open(scratch / "pdf-render.png") as preview:
                preview.thumbnail((560, 315), Image.Resampling.LANCZOS)
                preview.convert("RGB").save(out / f"{stamp}-pdf-render-preview.jpg", quality=86)
            assert (await verify_source(page, app_url, frame, raw_path, spec["sha256"])) == (before, shapes)
            assert not actions
            records[stamp] = {"browser": state, "frame": frame, "pre_fit": start, "fitted": focused,
                              "export_mode": {"PNG": "selected-frame toolbar", "JPG": "top bar selected targets",
                                              "PDF": "top bar selected targets", "scale": "1x"},
                              "layer_reselected_before": reselected,
                              "source_paid_png_sha256": spec["sha256"], "native_1x_before_after_sha256": board_sha,
                              "historical_board_export_sha256": archived_board_sha, "original_vs_native_footer_diff": diff_bounds,
                              "source_paid_png_byte_equal_before_and_after": True, "downloads": files}
            await context.close()
        await browser.close()

    assert not mock_ws["quotes"] and not mock_ws["submits"]
    receipt = {"head": head, "tree": tree, "dist": dist, "sources": {
        "touch_commit": TOUCH_SOURCE, "touch_file_blob": zoom_blob,
        "export_commit": EXPORT_SOURCE, "export_file_blob": export_blob},
        "matrix": records, "new_direction_answers": 0, "new_stage_two_quotes": 0, "vendor_requests": 0, "new_cost_usd": 0}
    (out / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
