"""Exercise native offline derivative placement, reopen, and true-size comparisons."""

from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

from playwright.async_api import async_playwright, expect

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401


FIXTURE = Path(__file__).parent
PROJECT = "kigu-local-cleanup-qa"
SCALES = (128, 64, 32)


def comparison(urls, source_origin):
    cards = []
    for title, url in urls:
        figures = "".join(f'<figure><img src="{escape(url)}" width="{size}" height="{size}" alt="">'
                          f"<figcaption>{size} px</figcaption></figure>" for size in SCALES)
        cards.append(f'<section><h2>{title}</h2><img class="large" src="{escape(url)}" '
                     f'width="340" height="340" alt="{title}"><div class="sizes">{figures}</div></section>')
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
      <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src {source_origin}; style-src 'unsafe-inline'">
      <title>KIGU small-size comparison</title>
      <style>
        *{{box-sizing:border-box}} body{{margin:0;background:#e9e8e3;color:#181916;font:18px/1.5 system-ui,sans-serif}}
        main{{max-width:1000px;margin:auto;padding:32px}} h1{{font-size:32px;margin:0}} p{{margin:8px 0 22px}}
        article{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:32px}} h2{{font-size:20px;margin:0 0 10px}}
        section{{min-width:0}} img{{display:block;outline:1px solid #d0d0cc}} .large{{width:min(100%,340px);height:auto}}
        .sizes{{display:flex;gap:25px;align-items:end;margin-top:24px}} figure{{margin:0}}
        figcaption{{font:14px monospace;color:#40433c;margin-top:8px}}
      </style>
      <main><h1>KIGU · 小尺寸对照</h1><p>冻结原件和离线矢量清理稿，使用同一显示尺寸。</p>
      <article>{''.join(cards)}</article></main></html>"""


async def test_kigu_cleanup(app_url, mock_ws, ws_forward):
    pin = json.loads((FIXTURE / "pin.json").read_text())
    actual = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True)
    assert actual.splitlines() == [pin[key] for key in ("head", "tree", "dist")]
    geometry = json.loads((FIXTURE / "geometry.json").read_text())
    output = Path(os.environ["KIGU_OUT"])
    original = Path(os.environ["KIGU_ORIGINAL"])
    assets = (
        ("归档原件 / Qwen original", original, geometry["source_sha256"]),
        ("离线清理 / Offline cleanup", FIXTURE / "kigu-cleanup-2048.png", geometry["derived_sha256"]),
    )
    write_settings(**{"enable-mcp": True})

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1440, "height": 920}, locale="en-US")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws([?]|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("""
            localStorage.setItem("comfyart.lang","en");
            localStorage.setItem("comfyart.theme","light");
            localStorage.setItem("comfyart.e2e","1");
        """)
        await page.goto(app_url + f"?project={PROJECT}&new=1")
        await page.wait_for_function("() => !!window.__caEditor")
        project, _ = await _bind_open_project(page)
        calls = []
        browser_images = {}
        origin = urlsplit(app_url)

        async def tool(name, arguments):
            calls.append(name)
            response = await page.request.post(urljoin(app_url, f"/api/comfyart/mcp?project={project}"), data={
                "jsonrpc": "2.0", "id": len(calls), "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            })
            assert response.ok, response.status
            result = (await response.json())["result"]
            assert not result.get("isError"), result
            [content] = result["content"]
            return json.loads(content["text"])

        async def attached():
            return {item["id"]: item for item in (await tool("get_canvas", {}))["shapes"] if item["type"] == "image"}

        async def check_image(item, digest):
            url = urljoin(app_url, item["url"])
            assert urlsplit(url).netloc == origin.netloc and item["pixels"] == "2048x2048"
            response = await page.request.get(url, max_redirects=0)
            assert response.ok and sha256(await response.body()).hexdigest() == digest
            return url

        for index, (title, filepath, digest) in enumerate(assets, start=1):
            assert sha256(filepath.read_bytes()).hexdigest() == digest
            await page.locator("input[type=file][accept*=image]").first.set_input_files(filepath)
            await page.wait_for_function(
                "n => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').length === n",
                arg=index,
            )
            current = await attached()
            [identifier] = set(current) - browser_images.keys()
            await check_image(current[identifier], digest)
            browser_images[identifier] = (title, digest)

        frame = (await tool("create_frame", {"name":"KIGU · Local cleanup comparison","width":1200,"height":670,
                                             "x":0,"y":0}))["id"]
        await tool("add_shape", {"frame":frame,"kind":"rect","x":0,"y":0,"width":1200,"height":670,"fill":"#e9e8e3"})
        images = list(browser_images)
        updated = await tool("update_shapes", {"updates": [
            {"id": identifier, "frame": frame, "x": 55 + (590 * col), "y": 115, "width": 500, "height": 500}
            for col, identifier in enumerate(images)
        ]})
        assert updated["updated"] == images
        text_args = {"frame":frame,"width":500,"font":"Noto Sans CJK SC","color":"#272925"}
        header = (await tool("add_text", {**text_args, "text":"KIGU · 离线衍生稿对照","x":55,"y":16,"font_size":29}))["id"]
        captions = []
        for col, (title, _digest) in enumerate(browser_images.values()):
            captions.append((await tool("add_text", {**text_args,"text":title,"x":55 + (590 * col),
                                                      "y":73,"font_size":21}))["id"])

        async def persist_and_open(ids):
            for _ in range(70):
                response = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
                assert response.ok
                snapshot = json.dumps(await response.json())
                if all(identifier in snapshot for identifier in ids):
                    break
                await page.wait_for_timeout(100)
            else:
                raise AssertionError("Project autosave did not contain the comparison shapes")
            ws_forward.clear()
            mcp_commands._pages.clear()
            await page.goto(app_url + f"?project={project}")
            await page.wait_for_function("() => !!window.__caEditor")
            await _bind_open_project(page)

        await persist_and_open([frame, header, *images, *captions])
        statuses = await attached()
        assert set(statuses) == set(images)
        assert all(statuses[identifier]["frame"] == frame for identifier in images)
        material = [(title, await check_image(statuses[identifier], digest))
                    for identifier, (title, digest) in browser_images.items()]
        await tool("focus", {"ids":[frame]})
        await page.evaluate("() => { window.__caEditor.selectNone(); }")
        await page.locator(".lm-loader").wait_for(state="hidden")
        await expect(page.locator(".tl-image")).to_have_count(2)
        await page.wait_for_timeout(350)
        await page.screenshot(path=output / "01-canvas-after-reload.jpg", type="jpeg", quality=89)

        html = comparison(material, f"{origin.scheme}://{origin.netloc}")
        preview = (await tool("place_html", {"html":html,"name":"KIGU · 128/64/32 px","width":1090,"height":700,
                                              "x":1320,"y":0}))["id"]
        await persist_and_open([frame, *images, preview])
        await tool("focus", {"ids":[preview]})
        await page.get_by_role("button", name="Preview", exact=True).click()
        embed = page.locator(".ca-htmlpreview iframe")
        await embed.wait_for()
        assert await embed.get_attribute("sandbox") == "allow-scripts"
        child = await (await embed.element_handle()).content_frame()
        await expect(child.get_by_role("heading", name="KIGU · 小尺寸对照")).to_be_visible()
        await child.evaluate("async () => { await document.fonts.ready; await Promise.all([...document.images].map(i => i.decode())); }")
        thumbnail_sizes = await child.locator("figure img").evaluate_all(
            "imgs => imgs.map(img => [img.width,img.height,img.naturalWidth,img.naturalHeight])")
        assert thumbnail_sizes == [[side, side, 2048, 2048] for side in SCALES] * 2
        await page.wait_for_timeout(350)
        await embed.screenshot(path=output / "02-native-128-64-32.png")
        assert not mock_ws["submits"] and not mock_ws["quotes"]
        evidence = {"pin":pin,"project_reopens":2,"source_sha256":geometry["source_sha256"],
                    "derived_sha256":geometry["derived_sha256"],"original_and_derived_native_hash_match":True,
                    "verified_actual_thumbnail_sizes":list(SCALES),"source_pixels":[2048,2048],
                    "thumbnail_native_sandbox":"allow-scripts","scope":"offline derivative from accepted original",
                    "tool_calls":sorted(set(calls)),"provider_quotes":0,"provider_submits":0,"provider_spend_usd":0}
        (output / "receipt.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2)+"\n")
        await browser.close()
