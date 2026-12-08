"""Reach the shared fit-selection action from the touch zoom menu."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urljoin, urlsplit

from playwright.async_api import async_playwright

from test_a_class_fullapp_e2e_911 import ws_forward  # noqa: F401
from test_complete_palette import capture
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_native_mobile import app_canvas, position, prepare


BASE_SHA = "9db927553255a86a232e4efd698da977db7cac9e"


async def inspect_zoom(browser, app_url, board, saved, width, role, out):
    context = await browser.new_context(locale="zh-CN", viewport={"width": width, "height": 760},
                                        has_touch=True, is_mobile=True, device_scale_factor=1)
    await context.add_init_script("localStorage.setItem('comfyart.e2e','1');localStorage.setItem('comfyart.lang','zh')")
    project = f"yebai-touch-fit-{role.lower()}-{width}"
    saved_project = await context.request.put(urljoin(app_url, f"/api/comfyart/projects/{project}"),
                                              data={"name": "野白触屏定位回放", "snapshot": saved})
    assert saved_project.ok
    blocked_actions = []
    context.on("request", lambda req: blocked_actions.append(urlsplit(req.url).path) if any(
        part in urlsplit(req.url).path for part in ("/wavespeed/run", "/upload/image", "/bot/confirm", "/bot/answer")
    ) else None)
    page = await context.new_page()
    await app_canvas(page, urljoin(app_url, f"?project={project}"), [board["frame"], board["board"]])
    browser_state = await page.evaluate("""() => ({viewport:[innerWidth,innerHeight], screen_width:screen.width,
        touch_points:navigator.maxTouchPoints, pixel_ratio:devicePixelRatio, visibility:document.visibilityState})""")
    assert browser_state["viewport"] == [width, 760] and browser_state["screen_width"] == width
    assert browser_state["touch_points"] > 0 and browser_state["visibility"] == "visible"
    chat = page.get_by_title("收起对话区", exact=True)
    if await chat.is_visible():
        await chat.tap()
    menu = page.locator(".ca-zoom__btn")
    fit = page.locator(".ca-menu__item").filter(has=page.get_by_text("适应选中", exact=True))
    stamp = f"{role.lower()}-{width}"

    await page.touchscreen.tap(width // 2, 159)
    zero = await position(page, board["frame"])
    assert not zero["selected"]
    await menu.tap(timeout=5000)
    await page.get_by_text("显示全部", exact=True).wait_for(timeout=5000)
    zero_count = await fit.count()
    zero_disabled = None
    if zero_count:
        zero_disabled = not await fit.is_enabled()
        assert zero_disabled and await fit.get_by_text("Shift 2", exact=True).is_visible()
        bounds = await fit.bounding_box()
        await page.touchscreen.tap(bounds["x"]+bounds["width"]/2, bounds["y"]+bounds["height"]/2)
        assert await fit.is_visible()
        assert await position(page, board["frame"]) == zero
    await page.screenshot(path=out / f"{stamp}-zero.jpg", quality=90)
    await menu.tap(timeout=5000)
    await page.get_by_text("显示全部", exact=True).wait_for(state="hidden")

    await page.locator(".ca-tools").get_by_title("图层", exact=True).tap(timeout=5000)
    row = page.locator(".ca-layer").filter(has=page.get_by_text(board["name"], exact=True))
    await row.tap(timeout=5000)
    assert await row.get_attribute("data-on") == "true"
    await page.locator(".ca-side").get_by_title("关闭", exact=True).tap(timeout=5000)
    selected = await position(page, board["frame"])
    assert selected["selected"] == [board["frame"]]
    await menu.tap(timeout=5000)
    await page.get_by_text("显示全部", exact=True).wait_for(timeout=5000)
    selected_count = await fit.count()
    selected_enabled = bool(selected_count and await fit.is_enabled())
    await page.screenshot(path=out / f"{stamp}-selected-menu.jpg", quality=90)
    focused = None
    if selected_enabled:
        await fit.tap(timeout=5000)
        await fit.wait_for(state="hidden")
        await page.wait_for_timeout(350)
        focused = await position(page, board["frame"])
        left, top, right, bottom = focused["screen"]
        assert focused["selected"] == [board["frame"]]
        assert 0 <= left < right <= width and 0 <= top < bottom <= 760
        assert right-left >= 0.7*width and abs((left+right)/2 - width/2) < 2
        assert focused["zoom"] > selected["zoom"]
        await page.screenshot(path=out / f"{stamp}-focused.jpg", quality=90)
        await page.touchscreen.tap(10, 159)
        cleared = await position(page, board["frame"])
        assert not cleared["selected"]
        await menu.tap(timeout=5000)
        assert await fit.is_disabled()
    original = sha256((await capture(page, board["board"]))[0]).hexdigest()
    assert original == board["source"] and not blocked_actions
    await context.close()
    return {"browser": browser_state, "zero_selection_count": zero_count, "zero_selection_disabled": zero_disabled,
            "selected_menu_count": selected_count, "selected_menu_enabled": selected_enabled,
            "selection_before": selected, "selection_focused": focused,
            "after_clear_disabled": focused is not None, "original_board_export_sha256": original}


async def test_touch_fit_selection(app_url, mock_ws, ws_forward):
    import folder_paths
    out = Path(os.environ["YEBAI_ARTIFACTS"])
    source = Path(os.environ["YEBAI_EDITABLE_SEED"])
    saved = (source / "reopened-editable-project.json").read_bytes()
    past = (source / "receipt.json").read_bytes()
    assert sha256(saved).hexdigest() == "c8c4ff10960a3e1abf99aa1ffe83fb8d222b4bc1f78525598a5e0a871b40b71b"
    assert sha256(past).hexdigest() == "b5479384fd4e28ef90eb512c02c23644df693626932870099c9e757138cb8021"
    specs = {row["direction"]: row for row in json.loads(Path(os.environ["YEBAI_SWATCH_LAYOUT"]).read_text())["boards"]}
    paid = Path(os.environ["YEBAI_PAID_ORIGINALS"])
    wave_output = Path(folder_paths.STATE["base"]) / "output" / "wavespeed"
    wave_output.mkdir(exist_ok=True)
    for index, spec in enumerate(specs.values(), start=1):
        original = paid / spec["file"]
        assert sha256(original.read_bytes()).hexdigest() == spec["sha256"]
        (wave_output / f"ws_task{index}_0.png").symlink_to(original)
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    previous = json.loads(past)
    assert not previous["direction_options"]["selected"] and previous["direction_options"]["submit_disabled"]
    matrix = {}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        restored, companions = await prepare(browser, app_url, ws_forward, specs, json.loads(saved), previous)
        for role in "BC":
            for width in (320, 390):
                matrix[f"{role}-{width}"] = await inspect_zoom(browser, app_url, companions[role], restored, width, role, out)
        await browser.close()
    assert not mock_ws["quotes"] and not mock_ws["submits"]
    receipt = {"head": pins[0], "tree": pins[1], "dist": pins[2], "comparison_main": BASE_SHA,
               "matrix": matrix, "new_stage_two_quotes": 0, "external_provider_requests": 0, "new_cost_usd": 0}
    (out / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    for result in matrix.values():
        assert result["zero_selection_count"] == 1 and result["zero_selection_disabled"]
        assert result["selected_menu_count"] == 1 and result["selected_menu_enabled"] and result["selection_focused"]
        assert result["after_clear_disabled"]
