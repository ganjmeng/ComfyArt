"""Touch the archived paid direction companions on the native mobile canvas."""
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageChops
from playwright.async_api import async_playwright

from test_a_class_fullapp_e2e_911 import _bind_open_project, ws_forward  # noqa: F401
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_mobile_palettes import add_companion, wait_saved
from test_complete_palette import capture


async def app_canvas(page, project_url, ids):
    await page.goto(project_url)
    await page.wait_for_function("ids => !!window.__caEditor && ids.every(id => window.__caEditor.getShape(id))",
                                 arg=ids, timeout=12000)
    await page.evaluate("document.fonts.ready")


async def position(page, identifier):
    return await page.evaluate("""id => {
        const editor = window.__caEditor;
        const bounds = editor.getShapePageBounds(id);
        const a = editor.pageToScreen({x:bounds.x,y:bounds.y});
        const b = editor.pageToScreen({x:bounds.maxX,y:bounds.maxY});
        return {screen:[a.x,a.y,b.x,b.y], viewport:[innerWidth,innerHeight],
                zoom:editor.getZoomLevel(), selected:editor.getSelectedShapeIds()};
    }""", identifier)


async def prepare(browser, app_url, ws_forward, specs, seed, previous):
    context = await browser.new_context(locale="zh-CN", viewport={"width": 1440, "height": 900})
    await context.add_init_script("localStorage.setItem('comfyart.e2e','1');localStorage.setItem('comfyart.lang','zh')")
    await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
    project = "yebai-native-mobile-gate"
    project_api = urljoin(app_url, f"/api/comfyart/projects/{project}")
    created = await context.request.put(project_api, data={"name": "野白手机画布回放", "snapshot": seed})
    assert created.ok
    project_url = urljoin(app_url, f"?project={project}")
    ids = {role: previous["boards"][role]["frame_id"] for role in "BC"}
    page = await context.new_page()
    await app_canvas(page, project_url, list(ids.values()))
    assert (await _bind_open_project(page))[0] == project
    boards = await page.evaluate("""ids => Object.fromEntries(Object.entries(ids).map(([role,id]) => {
        const b = window.__caEditor.getShapePageBounds(id);
        return [role,{id,x:b.x,y:b.y,height:b.h}];
    }))""", ids)
    companions = {}
    for role in "BC":
        source = sha256((await capture(page, ids[role]))[0]).hexdigest()
        assert source == previous["boards"][role]["after_reopen_png_sha256"]
        spec = specs[role]
        frame, title, name = await add_companion(project, role, spec["label"], spec["swatches"], boards[role])
        raw, objects = await capture(page, frame)
        companions[role] = {"frame": frame, "title": title, "name": name, "board": ids[role], "source": source,
                            "digest": sha256(raw).hexdigest(), "objects": objects}
    await wait_saved(page, app_url, project, [info["frame"] for info in companions.values()] +
                     [obj["id"] for info in companions.values() for obj in info["objects"]])
    response = await context.request.get(project_api)
    assert response.ok
    saved = await response.json()
    await context.close()
    return saved, companions


async def inspect_touch(browser, app_url, board, saved, width, role, out):
    context = await browser.new_context(locale="zh-CN", viewport={"width": width, "height": 760},
                                        has_touch=True, is_mobile=True, device_scale_factor=1)
    await context.add_init_script("localStorage.setItem('comfyart.e2e','1');localStorage.setItem('comfyart.lang','zh')")
    project = f"yebai-native-mobile-{role.lower()}-{width}"
    endpoint = urljoin(app_url, f"/api/comfyart/projects/{project}")
    saved_project = await context.request.put(endpoint, data={"name": "野白手机画布回放", "snapshot": saved})
    assert saved_project.ok
    requests = []
    context.on("request", lambda req: requests.append(urlsplit(req.url).path) if any(
        part in urlsplit(req.url).path for part in ("/wavespeed/run", "/wavespeed/upload", "/upload/image", "/bot/confirm", "/bot/answer")
    ) else None)
    project_url = urljoin(app_url, f"?project={project}")
    page = await context.new_page()
    await app_canvas(page, project_url, [board["frame"], board["board"]])
    browser_state = await page.evaluate("""() => ({viewport:[innerWidth,innerHeight],
        screen_width:screen.width, pixel_ratio:devicePixelRatio, touch_points:navigator.maxTouchPoints,
        visibility:document.visibilityState})""")
    assert browser_state["viewport"] == [width, 760] and browser_state["screen_width"] == width
    assert browser_state["visibility"] == "visible" and browser_state["touch_points"] > 0
    assert browser_state["pixel_ratio"] == 1
    chat = page.get_by_title("收起对话区", exact=True)
    if await chat.is_visible():
        await chat.tap()
    layer_button = page.locator(".ca-tools").get_by_title("图层", exact=True)
    await layer_button.tap(timeout=5000)
    layer = page.locator(".ca-layer").filter(has=page.get_by_text(board["name"], exact=True))
    await layer.tap(timeout=5000)
    assert await layer.get_attribute("data-on") == "true"
    await page.locator(".ca-side").get_by_title("关闭", exact=True).tap(timeout=5000)
    await page.wait_for_timeout(350)
    item = await position(page, board["frame"])
    await page.screenshot(path=out / f"{role.lower()}-{width}-after-layer.jpg", quality=87)
    await page.locator(".ca-zoom__btn").tap(timeout=5000)
    touch_menu_selection_action = await page.get_by_role("button", name="适应选中", exact=True).count()
    await page.get_by_role("button", name="缩放至 50%", exact=True).tap(timeout=5000)
    await page.wait_for_timeout(350)
    zoomed = await position(page, board["frame"])
    await page.screenshot(path=out / f"{role.lower()}-{width}-after-zoom.jpg", quality=87)
    assert abs(zoomed["zoom"] - 0.5) < 0.0001
    left, top, right, bottom = zoomed["screen"]
    zoomed["frame_visible"] = right > 0 and bottom > 0 and left < width and top < 760

    await page.locator(".tl-container").focus(timeout=5000)
    await page.keyboard.press("Shift+Digit2")
    await page.wait_for_timeout(350)
    keyboard_fit = await position(page, board["frame"])
    left, top, right, bottom = keyboard_fit["screen"]
    assert keyboard_fit["selected"] == [board["frame"]]
    assert left >= -1 and top >= -1 and right <= width + 1 and bottom <= 761, keyboard_fit
    assert right - left > item["screen"][2] - item["screen"][0]
    await page.screenshot(path=out / f"{role.lower()}-{width}-keyboard-fit.jpg", quality=87)

    toolbar = page.locator(".ca-toolbar--frame")
    play = toolbar.get_by_title("全屏播放", exact=True)
    await play.scroll_into_view_if_needed(timeout=5000)
    await play.tap(timeout=5000)
    slide = page.locator(".ca-slideshow")
    image = slide.locator("img")
    await image.wait_for(timeout=12000)
    await page.wait_for_function("document.querySelector('.ca-slideshow img')?.naturalWidth > 0", timeout=5000)
    fullscreen = await image.evaluate("""img => {
        const bounds = img.getBoundingClientRect();
        return {asset:[img.naturalWidth,img.naturalHeight], box:[bounds.x,bounds.y,bounds.width,bounds.height],
                viewport:[innerWidth,innerHeight], fullscreen:!!document.fullscreenElement};
    }""")
    assert fullscreen["asset"][0] >= 1280 and fullscreen["asset"][1] >= 1264
    assert fullscreen["box"][2] >= width - 1
    assert fullscreen["box"][0] >= -1 and fullscreen["box"][1] >= 0
    assert abs(fullscreen["asset"][0] / fullscreen["asset"][1] - 640 / 632) < 0.001
    fullscreen["effective_label_css_px"] = round(fullscreen["box"][2] * 36 / 640, 2)
    presenter_buttons = await slide.get_by_role("button", include_hidden=False).evaluate_all(
        "buttons => buttons.map(b => b.title)")
    assert presenter_buttons == ["上一张", "下一张", "退出"]
    await page.screenshot(path=out / f"{role.lower()}-{width}-fullscreen.jpg", quality=89)
    await slide.get_by_title("退出", exact=True).tap(timeout=5000)
    await slide.wait_for(state="hidden")
    await page.wait_for_function("!document.fullscreenElement", timeout=5000)
    assert (await position(page, board["frame"]))["selected"] == [board["frame"]]

    export = toolbar.get_by_title("导出画板", exact=True)
    await export.scroll_into_view_if_needed(timeout=5000)
    await export.tap(timeout=5000)
    await page.get_by_text("导出选项", exact=True).wait_for()
    assert await page.get_by_role("button", name="PNG", exact=True).get_attribute("data-on") == "true"
    scale = page.get_by_role("button", name="1x", exact=True)
    await scale.tap()
    assert await scale.get_attribute("data-on") == "true"
    heading = page.get_by_text("倍率", exact=True)
    assert await heading.is_visible()
    scale_options = await heading.locator("..").get_by_role("button").all_text_contents()
    assert scale_options == ["1x", "2x", "3x"]
    await page.screenshot(path=out / f"{role.lower()}-{width}-scale-options.jpg", quality=89)
    async with page.expect_download(timeout=12000) as file:
        await page.locator(".ca-panel__foot").get_by_role("button", name="导出", exact=True).tap()
    downloaded = await file.value
    exported = (await downloaded.path()).read_bytes()
    native, objects = await capture(page, board["frame"])
    assert objects == board["objects"]
    assert sha256(native).hexdigest() == board["digest"]
    with Image.open(BytesIO(exported)) as actual:
        download_dimensions = list(actual.size)
    assert download_dimensions[0] % 640 == download_dimensions[1] % 632 == 0
    observed_ratio = download_dimensions[0] // 640
    assert observed_ratio in (1, 2) and download_dimensions == [640 * observed_ratio, 632 * observed_ratio]
    comparable = await page.evaluate("""async ({id, ratio}) => {
        const result = await window.__caEditor.toImage([id], {format:'png',scale:1,pixelRatio:ratio,
                                                             background:false,padding:0});
        return await new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result.split(',')[1]);
            reader.onerror = reject;
            reader.readAsDataURL(result.blob);
        });
    }""", {"id": board["frame"], "ratio": observed_ratio})
    (out / f"{role.lower()}-{width}-touch-export.png").write_bytes(exported)
    with Image.open(BytesIO(exported)) as actual, Image.open(BytesIO(b64decode(comparable))) as expected:
        assert actual.size == expected.size
        assert ImageChops.difference(actual.convert("RGBA"), expected.convert("RGBA")).getbbox(alpha_only=False) is None
    assert sha256((await capture(page, board["board"]))[0]).hexdigest() == board["source"]
    assert not requests
    await context.close()
    return {"browser_state": browser_state, "layer_tap": item, "absolute_zoom_50": zoomed, "touch_zoom_menu_selection_action_count": touch_menu_selection_action,
            "keyboard_shift_digit_2": keyboard_fit, "fullscreen": fullscreen,
            "presenter_button_titles": presenter_buttons, "returned_to_same_selection_after_fullscreen": True,
            "download_control": {"trigger": "导出画板", "title": "导出选项", "scale_label": "倍率",
                                 "choices": scale_options, "selected_label": "1x", "format": "PNG"},
            "download_sha256": sha256(exported).hexdigest(), "native_export_sha256": board["digest"],
            "download_dimensions": download_dimensions, "download_selected_scale": 1, "download_raster_ratio": observed_ratio,
            "identical_export_artboard_pixels": True, "unchanged_source_board_sha256": board["source"]}


async def test_native_mobile(app_url, mock_ws, ws_forward):
    import folder_paths
    output = Path(os.environ["YEBAI_ARTIFACTS"])
    specs = {row["direction"]: row for row in json.loads(Path(os.environ["YEBAI_SWATCH_LAYOUT"]).read_text())["boards"]}
    seed_path = Path(os.environ["YEBAI_EDITABLE_SEED"])
    seed = (seed_path / "reopened-editable-project.json").read_bytes()
    prior = (seed_path / "receipt.json").read_bytes()
    assert sha256(seed).hexdigest() == "c8c4ff10960a3e1abf99aa1ffe83fb8d222b4bc1f78525598a5e0a871b40b71b"
    assert sha256(prior).hexdigest() == "b5479384fd4e28ef90eb512c02c23644df693626932870099c9e757138cb8021"
    originals = Path(os.environ["YEBAI_PAID_ORIGINALS"])
    wave_output = Path(folder_paths.STATE["base"]) / "output" / "wavespeed"
    wave_output.mkdir(exist_ok=True)
    for index, spec in enumerate(specs.values(), start=1):
        source = originals / spec["file"]
        assert sha256(source.read_bytes()).hexdigest() == spec["sha256"]
        (wave_output / f"ws_task{index}_0.png").symlink_to(source)
    previous = json.loads(prior)
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins == previous["pin"]
    assert not previous["direction_options"]["selected"] and previous["direction_options"]["submit_disabled"]
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        saved, companions = await prepare(browser, app_url, ws_forward, specs, json.loads(seed), previous)
        records = {}
        for role, widths in (("B", (320, 390)), ("C", (320, 390))):
            for width in widths:
                records[f"{role}-{width}"] = await inspect_touch(browser, app_url, companions[role], saved, width, role, output)
        await browser.close()
    assert not mock_ws["quotes"] and not mock_ws["submits"]
    receipt = {"pin": pins, "mobile": records, "prior_direction_selected": [], "new_stage_two_quotes": 0,
               "external_provider_requests": 0, "new_cost_usd": 0}
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
