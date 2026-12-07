"""Verify trusted Chromium clipboard paste in a clean, ordinary project."""

from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from playwright.async_api import async_playwright, expect

import loopback_fixture as shared
import reference_panel_replay as scenario
from loopback_fixture import local_app, mock_ws, ws_forward  # noqa: F401
from project_isolation import NOTE, open_panel, persisted_reference, project_id

OUT = Path(os.environ["PACKAGING_QA_OUT"])
OBSERVE_PASTE = """() => {
    window.addEventListener('paste', (event) => {
        const files = Array.from(event.clipboardData?.files ?? []);
        window.referencePaste = new Promise((resolve, reject) => {
            queueMicrotask(async () => {
                try {
                    const metadata = await Promise.all(files.map(async file => {
                        const bytes = await file.arrayBuffer();
                        const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
                        return {
                            name: file.name,
                            size: file.size,
                            mime: file.type,
                            sha256: Array.from(digest, b => b.toString(16).padStart(2, '0')).join(''),
                        };
                    }));
                    resolve({
                        trusted: event.isTrusted,
                        defaultPrevented: event.defaultPrevented,
                        composerTarget: event.target.closest('.ca-composer__input') !== null,
                        files: metadata,
                    });
                } catch (error) {
                    reject(error);
                }
            });
        });
    }, {capture: true, once: true});
}"""
WRITE_CLIPBOARD = """async (source) => {
    const png = new Blob([Uint8Array.from(atob(source), b => b.charCodeAt(0))], {type: 'image/png'});
    await navigator.clipboard.write([new ClipboardItem({'image/png': png})]);
    const [entry] = await navigator.clipboard.read();
    const clipboard = await entry.getType('image/png');
    async function pixels(blob) {
        const bitmap = await createImageBitmap(blob);
        const surface = new OffscreenCanvas(bitmap.width, bitmap.height);
        const ctx = surface.getContext('2d', {willReadFrequently: true});
        ctx.drawImage(bitmap, 0, 0);
        const rgba = ctx.getImageData(0, 0, bitmap.width, bitmap.height).data;
        const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', rgba));
        return {
            width: bitmap.width,
            height: bitmap.height,
            sha256: Array.from(digest, b => b.toString(16).padStart(2, '0')).join(''),
        };
    }
    const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', await clipboard.arrayBuffer()));
    return {
        inputPixels: await pixels(png),
        nativeClipboardPixels: await pixels(clipboard),
        pngSha256: Array.from(digest, b => b.toString(16).padStart(2, '0')).join(''),
        bytes: clipboard.size,
    };
}"""


async def test_trusted_clipboard_and_ordinary_project_reload(local_app, mock_ws, ws_forward):
    actual = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert actual == [scenario.PIN[key] for key in ("head", "tree", "dist")]
    shared.write_settings(**scenario.PROFILE)
    source = scenario.frozen.REF.read_bytes()
    assert sha256(source).hexdigest() == scenario.frozen.REF_SHA
    evidence = {
        "pins": scenario.PIN,
        "entry": "ordinary Agent project opened from Home rail in a fresh Chromium context",
        "source_png_sha256": scenario.frozen.REF_SHA,
        "source_png_bytes": len(source),
        "application_posts": [],
    }
    await_block = re.compile(r"/(?:send|answer|continue|wavespeed/run)(?:[?#]|$)")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        page = await scenario.setup_page(browser, {"width": 1440, "height": 900}, ws_forward)
        await page.route(await_block, lambda route: route.abort() if route.request.method == "POST" else route.continue_())
        posts = re.compile(r"/(?:send|answer|continue|wavespeed/run|upload/image)$")
        page.on(
            "request",
            lambda request: evidence["application_posts"].append(urlsplit(request.url).path)
            if request.method == "POST" and posts.search(urlsplit(request.url).path) else None,
        )
        try:
            await page.goto(local_app)
            await page.get_by_test_id("rail-new").click()
            composer = page.locator(".ca-composer__input")
            await expect(composer).to_be_visible(timeout=16000)
            await page.locator(".lm-loader").wait_for(state="detached")
            await expect(page.get_by_test_id("composer-skill-chip")).to_have_count(0)
            ident = project_id(page.url)
            await page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=local_app.rstrip("/"))
            await page.bring_to_front()
            text_sample = "准备参考的普通文字"
            await page.evaluate("(text) => navigator.clipboard.writeText(text)", text_sample)
            await page.evaluate(OBSERVE_PASTE)
            await composer.focus()
            await page.keyboard.press("Control+v")
            await page.wait_for_function("!!window.referencePaste")
            plain = await page.evaluate("window.referencePaste")
            assert plain == {"trusted": True, "defaultPrevented": False, "composerTarget": True, "files": []}
            await expect(composer).to_have_value(text_sample)
            await expect(scenario.loose_capsule(page)).to_have_count(0)
            assert not evidence["application_posts"]
            evidence["plain_text_paste"] = {"trusted": True, "input_value_matches": True, "image_posts": 0}
            await composer.fill("")
            await page.evaluate("delete window.referencePaste")
            clipboard = await page.evaluate(WRITE_CLIPBOARD, b64encode(source).decode())
            evidence["clipboard"] = clipboard
            assert clipboard["inputPixels"] == clipboard["nativeClipboardPixels"]
            await page.evaluate(OBSERVE_PASTE)
            await composer.focus()
            await page.keyboard.press("Control+v")
            await page.wait_for_function("!!window.referencePaste")
            paste = await page.evaluate("window.referencePaste")
            evidence["paste"] = paste
            assert paste["trusted"] and paste["composerTarget"] and paste["defaultPrevented"]
            [file] = paste["files"]
            assert file["mime"] == "image/png" and file["size"] == clipboard["bytes"]
            assert file["sha256"] == clipboard["pngSha256"]

            _, card = await scenario.one_reference_panel(page)
            chip = scenario.loose_capsule(page)
            await expect(chip).to_have_count(1)
            original = await chip.locator("img").get_attribute("src")
            assert original
            await card.get_by_test_id("project-reference-note").click()
            note_input = card.get_by_test_id("project-reference-note-input")
            await note_input.fill(NOTE)
            await note_input.press("Tab")
            await expect(card.get_by_test_id("project-reference-note")).to_have_text(NOTE)
            await persisted_reference(page, ident, original)
            url = urljoin(page.url, original)
            assert urlsplit(url).hostname == "127.0.0.1"
            received = await page.request.get(url)
            assert received.ok and received.headers.get("content-type") == "image/png"
            received_bytes = await received.body()
            assert len(received_bytes) == file["size"]
            assert sha256(received_bytes).hexdigest() == file["sha256"]
            assert not await shared.canvas_images(page)
            evidence["stored"] = {"sha256": file["sha256"], "bytes": len(received_bytes), "note": NOTE, "loose_chips": 1}
            await page.screenshot(path=str(OUT / "01-native-paste.png"))

            await page.reload()
            await expect(composer).to_be_visible(timeout=16000)
            await page.locator(".lm-loader").wait_for(state="detached")
            assert project_id(page.url) == ident
            await expect(page.get_by_test_id("composer-skill-chip")).to_have_count(0)
            await open_panel(page)
            _, restored = await scenario.one_reference_panel(page)
            await expect(restored.get_by_test_id("project-reference-note")).to_have_text(NOTE)
            await expect(chip).to_have_count(0)
            await persisted_reference(page, ident, original)
            assert not await shared.canvas_images(page)
            await page.screenshot(path=str(OUT / "02-reloaded-project-reference.png"))

            await composer.fill("@")
            menu = page.get_by_test_id("at-menu").locator('[data-at-group="references"]')
            await menu.get_by_role("button", name=file["name"], exact=True).click()
            await expect(chip).to_have_count(1)
            assert await chip.locator("img").get_attribute("src") == original
            assert not await shared.canvas_images(page)
            evidence["reload"] = {"note_matches": True, "source_unchanged": True, "loose_chips_before_at": 0, "loose_chips_after_at": 1}
            await page.screenshot(path=str(OUT / "03-reused-with-at.png"))
            assert evidence["application_posts"] == ["/api/upload/image"]
            assert all(not mock_ws[key] for key in ("quotes", "submits", "uploads"))
            evidence["passed"] = True
        finally:
            evidence["supplier_counts"] = {key: len(mock_ws[key]) for key in ("quotes", "submits", "uploads")}
            shared.save("evidence.json", evidence)
            await browser.close()
