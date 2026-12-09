"""Compare an external Skill MCP delivery with the real 1× artboard toolbar download."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from time import monotonic
from urllib.parse import parse_qs, urljoin, urlsplit
from zipfile import ZipFile

from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from test_e2e_create_entry_650 import _listing


NAME = "SONA Crop Recipe QA"
SLUG = "sona-crop-recipe-qa"
SIDE = "mosaic.json"
SOURCE = Path(os.environ["SONA_PAID"])
SOURCE_SHA = "fe91c4b178b5fa6b65c9255c31f88a395794338819a0ec4fff5d751e5007c58f"
SOURCE_DIMS = [2560, 1440]
RECIPES = [
    {"name": "QA alternate recipe", "crop": [820,396,1748,1052], "frame": [290,205], "source":SOURCE_DIMS},
    {"name": "SONA 铝镁合金 · 可编辑裁片", "crop": [96,400,800,1056], "frame": [220,205], "source":SOURCE_DIMS},
]
OUT = Path(os.environ["PACKAGING_QA_OUT"])
DONE = "已裁切并导出所选外部技能的 SONA 画板。"
PUBLISHED_CROP_SHA = "39d024c1a7458b5dcfe0674dc0bd0e402d73dcfefbdca6787ea1ab7de3f08877"


def zip_skill(recipe):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(f"{SLUG}/SKILL.md", f"""---
name: {NAME}
description: An editable cutout of the original SONA benefits canvas image.
---

Read bundled {SIDE} for the native source and destination dimensions.
Find the original in get_canvas. Use create_frame and place_image with the
bundle's source bounds normalized by the original asset dimensions.
Use export_artboard with the bundle's frame width and height to save a 1× PNG.
Do not generate or upload any other image. Keep the original unchanged.
""")
        archive.writestr(f"{SLUG}/{SIDE}", json.dumps(recipe, ensure_ascii=False))
    return {"name":"sona-crop-recipe.zip","mimeType":"application/zip","buffer":buffer.getvalue()}


class SharedCropPlanner:
    def __init__(self):
        self.phase = "selection"
        self.calls = []

    def call(self, tool, args, phase):
        self.calls.append({"tool":tool,"args":args})
        self.phase = phase
        reply = shared._calls((tool, args))
        reply["choices"][0]["message"]["tool_calls"][0]["id"] = f"crop-mcot-{len(self.calls)}"
        return reply

    def respond(self, messages):
        get = shared._last_tool_json
        if self.phase == "selection":
            user = shared._messages_text([message for message in messages if message.get("role") == "user"])
            selected = re.search(r"with action='read' and (id|name)=(?:'([^']+)'|\"([^\"]+)\")", user)
            assert selected, "missing actual selected Skill identity"
            field, single, double = selected.groups()
            self.selection = {field:single or double}
            return self.call("skill", {"action":"read", **self.selection}, "definition")
        if self.phase == "definition":
            definition = get(messages, "instructions")
            assert SIDE in definition["instructions"] and "export_artboard" in definition["instructions"]
            assert SIDE in definition["files"]
            self.skill = definition["id"]
            return self.call("skill", {"action":"read", "id":self.skill, "path":SIDE}, "recipe")
        if self.phase == "recipe":
            bundled = get(messages, "content")
            assert bundled["id"] == self.skill and bundled["path"] == SIDE
            self.recipe = json.loads(bundled["content"])
            return self.call("get_canvas", {}, "canvas")
        if self.phase == "canvas":
            source_dimensions = "x".join(map(str,self.recipe["source"]))
            [source] = [shape for shape in get(messages,"shapes")["shapes"]
                        if shape["type"] == "image" and shape.get("pixels") == source_dimensions]
            self.source = source["id"]
            w,h = self.recipe["frame"]
            x,y = source["x"] + source["width"] + 430, source["y"] + 40
            return self.call("create_frame", {"name":self.recipe["name"],"x":x,"y":y,"width":w,"height":h}, "placement")
        if self.phase == "placement":
            self.frame = get(messages,"id")["id"]
            left,top,right,bottom = self.recipe["crop"]
            width,height = self.recipe["source"]
            w,h = self.recipe["frame"]
            self.bounds = {"left":left/width, "top":top/height, "right":right/width, "bottom":bottom/height}
            return self.call("place_image", {"id":self.source,"frame":self.frame,"x":0,"y":0,
                                             "width":w,"height":h,"crop":self.bounds}, "export")
        if self.phase == "export":
            self.image = get(messages,"id")["id"]
            self.export_args = {"id":self.frame, "width":self.recipe["frame"][0],
                                "height":self.recipe["frame"][1], "background":False}
            self.export_start = monotonic()
            return self.call("export_artboard", self.export_args, "focus")
        if self.phase == "focus":
            self.first_export = get(messages,"sha256")
            assert self.first_export and self.first_export["id"] == self.frame and self.first_export["status"] == "done"
            self.export_elapsed_ms = round((monotonic() - self.export_start)*1000)
            return self.call("focus", {"ids":[self.frame]}, "finish")
        assert self.phase in ("finish","closed")
        self.phase = "closed"
        return shared._reply(DONE)


@pytest.fixture(autouse=True)
def config(monkeypatch, fresh_user_dir):
    monkeypatch.setattr(shared, "Script", SharedCropPlanner, raising=False)
    shared.write_settings(**{"bot-provider":"local-llm", "enable-bot":True,"enable-mcp":True,"llm_mode":"official",
                            "llm_provider":"deepseek", "agent-credits-usd":2.0, "memory-enabled":False,
                            "proactive-memory":False,"proactive-skills":False,"proactive-review":False})


async def import_skill(page, recipe, skill_id):
    await page.get_by_test_id("skills-create-menu").click()
    await page.get_by_test_id("skills-import").click()
    await page.get_by_test_id("skill-import-zip-input").set_input_files(zip_skill(recipe))
    await page.get_by_test_id("skill-import-dialog").wait_for(state="detached",timeout=15000)
    assert not await page.get_by_test_id("skill-import-error").count()
    await page.keyboard.press("Escape")
    card = page.get_by_test_id("skills-group-yours").locator(f'[data-testid="skills-wall-card"][data-skill="{skill_id}"]')
    await expect(card).to_be_visible(timeout=10000)
    return card


async def focus_capture(page, planner, filename):
    await page.locator(".lm-loader").wait_for(state="detached",timeout=12000)
    await page.locator(".ca-composer__input").wait_for(state="visible",timeout=12000)
    await page.evaluate("""id=>{const e=window.__caEditor; e.zoomToBounds(e.getShapePageBounds(id),
        {targetZoom:2, animation:{duration:0}}); e.selectNone()}""",planner.frame)
    await page.wait_for_function("""id => {
      const images = document.querySelectorAll('[data-shape-id="' + id + '"] img.tl-image');
      return images.length === 1 && images[0].complete && images[0].naturalWidth === 2560;
    }""",arg=planner.image,timeout=12000)
    await page.mouse.move(10,32)
    await page.screenshot(path=OUT/filename,type="jpeg",quality=90)


def view_link(base, url):
    path = urlsplit(url)
    assert not path.scheme and not path.netloc and path.path == "/api/view"
    assert "filename" in parse_qs(path.query)
    link = urljoin(base,url)
    assert urlsplit(link).netloc == urlsplit(base).netloc and urlsplit(link).hostname == "127.0.0.1"
    return link


async def mcp_png(page, artifact, frame, dimensions):
    assert artifact["status"] == "done" and artifact["format"] == "png"
    assert artifact["id"] == frame and [artifact["width"],artifact["height"]] == dimensions
    response = await page.request.get(view_link(page.url,artifact["url"]),max_redirects=0)
    assert response.status == 200
    data = await response.body()
    with Image.open(BytesIO(data)) as png:
        assert png.format == "PNG" and list(png.size) == dimensions
        png.verify()
    assert sha256(data).hexdigest() == artifact["sha256"] == PUBLISHED_CROP_SHA
    return data


async def ui_png(page, frame, dimensions, stem, capture_options=False):
    await page.evaluate("id => { window.__caEditor.select(id) }",frame)
    await page.get_by_title("导出画板",exact=True).click()
    modal = page.locator(".ca-modal__card").filter(has_text="导出选项")
    await modal.get_by_role("button",name="PNG",exact=True).click()
    await modal.get_by_role("button",name="1x",exact=True).click()
    await modal.get_by_role("checkbox").uncheck()
    if capture_options:
        await page.screenshot(path=OUT/"toolbar-png-1x.jpg",type="jpeg",quality=90)
    start = monotonic()
    async with page.expect_download() as pending:
        await modal.get_by_role("button",name="导出",exact=True).click()
    download = await pending.value
    path = OUT/f"{stem}.png"
    assert download.suggested_filename.lower().endswith(".png")
    await download.save_as(path)
    data = path.read_bytes()
    elapsed = round((monotonic()-start)*1000)
    with Image.open(BytesIO(data)) as png:
        assert png.format == "PNG" and list(png.size) == dimensions
        png.verify()
    assert sha256(data).hexdigest() == PUBLISHED_CROP_SHA
    return data,elapsed


def frame_delivery(result):
    return {name:result[name] for name in ("url","width","height","format")}


async def wait_saved(page,project_url,ids,expected_delivery):
    for _ in range(100):
        response = await page.request.get(project_url,max_redirects=0)
        saved = (await response.json())["document"]["store"] if response.ok else {}
        if all(id_ in saved for id_ in ids) and saved[ids[1]]["meta"].get("exported") == expected_delivery:
            return saved
        await page.wait_for_timeout(100)
    raise AssertionError("artboard export metadata did not persist")


async def reopen_project(page,project_url,ws_forward,ids):
    ws_forward.clear()
    shared.mcp_commands._pages.clear()
    await page.goto(project_url)
    await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))",arg=ids,timeout=12000)
    await page.locator(".lm-loader").wait_for(state="detached",timeout=12000)
    await shared._bind_open_project(page)


async def public_export(page, endpoint, arguments):
    start = monotonic()
    response = await page.request.post(endpoint,data={"jsonrpc":"2.0","id":"qa-export-after-reopen",
        "method":"tools/call","params":{"name":"export_artboard","arguments":arguments}})
    elapsed = round((monotonic()-start)*1000)
    assert response.ok
    reply = await response.json()
    assert "error" not in reply and not reply["result"]["isError"], reply
    return json.loads(reply["result"]["content"][0]["text"]),elapsed


async def test_composer_same_name_external_zip_creates_sona_crop(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    planner, requests, blocked = scripted_llm
    assert sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA
    with Image.open(SOURCE) as png:
        assert list(png.size) == SOURCE_DIMS
    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width":1440,"height":900},locale="zh-CN",
                                            service_workers="block",accept_downloads=True)
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route:route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"),lambda socket:ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        await page.route("**/api/userdata?dir=*", _listing)
        try:
            await page.goto(local_app)
            await page.get_by_test_id("rail-skills").click()
            await import_skill(page,RECIPES[0],SLUG)
            selected_id = SLUG+"-2"
            selected = await import_skill(page,RECIPES[1],selected_id)
            await selected.get_by_role("heading",name=NAME).click()
            await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(NAME,timeout=10000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands,"_open_pages",lambda:dict(shared.mcp_commands._pages))
            await page.locator(".lm-loader").wait_for(state="detached")
            await page.locator(".ca-dock input[type=file][accept*=image]").set_input_files(str(SOURCE))
            await page.wait_for_function(r"""() => window.__caEditor?.getCurrentPageShapes().some(s =>
              s.type === 'image' && /\/view[?]/.test(window.__caEditor.getAsset(s.props.assetId)?.props.src || ''))""")
            original = await page.evaluate("""() => {
              const e=window.__caEditor, shape=e.getCurrentPageShapes().find(s=>s.type==="image");
              return {shape,asset:e.getAsset(shape.props.assetId)};
            }""")
            src = urljoin(page.url,original["asset"]["props"]["src"])
            assert urlsplit(src).hostname == "127.0.0.1"
            async def check_bytes():
                response = await page.request.get(src)
                assert response.ok and sha256(await response.body()).hexdigest() == SOURCE_SHA
            await check_bytes()
            composer = page.locator(".ca-composer__input")
            await composer.fill("请按所选技能的附件把画布上的成品做成可编辑裁片，并导出一份 1× PNG。保留原件。")
            turn_started = monotonic()
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            body = (await sent.value).request.post_data_json
            assert await shared._wait(lambda:planner.phase=="closed",timeout=40)
            composer_elapsed = round((monotonic()-turn_started)*1000)
            assert planner.skill == body["skill_id"] == selected_id and body["skill"] == NAME
            assert planner.recipe == RECIPES[1] and planner.source == original["shape"]["id"]
            await page.get_by_text(DONE,exact=True).wait_for()
            ids = [planner.source,planner.frame,planner.image]
            project_query = parse_qs(urlsplit(page.url).query)["project"][0]
            project_url = urljoin(page.url,f"/api/comfyart/projects/{project_query}")
            first = planner.first_export
            dimensions = planner.recipe["frame"]
            first_mcp_bytes = await mcp_png(page,first,planner.frame,dimensions)
            (OUT/"mcp-composer-delivery.png").write_bytes(first_mcp_bytes)
            saved = await wait_saved(page,project_url,ids,frame_delivery(first))
            clone = saved[planner.image]
            assert saved[planner.frame]["x"] > saved[planner.source]["x"] + saved[planner.source]["props"]["w"] + 400
            assert clone != original["shape"] and saved[planner.source] == original["shape"]
            assert clone["parentId"] == planner.frame and clone["props"]["assetId"] == original["asset"]["id"]
            w,h = planner.recipe["frame"]
            assert [clone["x"],clone["y"],clone["props"]["w"],clone["props"]["h"]] == [0,0,w,h]
            assert clone["props"]["crop"] == {
                "topLeft":{"x":planner.bounds["left"],"y":planner.bounds["top"]},
                "bottomRight":{"x":planner.bounds["right"],"y":planner.bounds["bottom"]}}
            await focus_capture(page,planner,"composer-delivery.jpg")
            ui_before,ui_before_ms = await ui_png(page,planner.frame,dimensions,"toolbar-before-reopen",capture_options=True)
            assert first_mcp_bytes == ui_before

            reopen_url = local_app+f"?project={project_query}"
            await reopen_project(page,reopen_url,ws_forward,ids)
            reopened = await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id))",ids)
            assert reopened == [saved[id_] for id_ in ids]
            assert await mcp_png(page,first,planner.frame,dimensions) == first_mcp_bytes
            await check_bytes()

            endpoint = urljoin(page.url,f"/api/comfyart/mcp?project={project_query}")
            second,second_mcp_ms = await public_export(page,endpoint,planner.export_args)
            second_mcp_bytes = await mcp_png(page,second,planner.frame,dimensions)
            (OUT/"mcp-after-reopen.png").write_bytes(second_mcp_bytes)
            ui_after,ui_after_ms = await ui_png(page,planner.frame,dimensions,"toolbar-after-reopen")
            assert first_mcp_bytes == ui_before == second_mcp_bytes == ui_after
            saved_after = await wait_saved(page,project_url,ids,frame_delivery(second))
            assert saved_after[planner.image] == clone and saved_after[planner.source] == original["shape"]
            frame_before = {**saved[planner.frame],"meta":{**saved[planner.frame]["meta"],"exported":frame_delivery(second)}}
            assert saved_after[planner.frame] == frame_before
            await reopen_project(page,reopen_url,ws_forward,ids)
            assert await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id))",ids) == [
                saved_after[id_] for id_ in ids
            ]
            assert await mcp_png(page,second,planner.frame,dimensions) == second_mcp_bytes
            await check_bytes()
            await focus_capture(page,planner,"native-composer-crop.jpg")
            assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"] or blocked)
            shared.save("receipt.json", {"pins": json.loads((OUT/"pins.json").read_text()),
                "browser_skill":body["skill"], "browser_skill_id":body["skill_id"],"selected_skill_id":selected_id,
                "selection_from_real_prompt":planner.selection,"actual_recipe":planner.recipe,
                "mcp_calls":planner.calls,"frame_id":planner.frame,"new_layer_id":planner.image,
                "saved_and_reopened_exact_shape_records":True,"original_sha256_before_and_after":SOURCE_SHA,
                "native_crop_size":dimensions, "published_crop_sha256":PUBLISHED_CROP_SHA,
                "composer_mcp_export":first, "mcp_export_after_reopen":second,
                "verified_in_app_paths_and_persisted_metadata":True,
                "both_mcp_and_both_real_toolbar_downloads_equal_frozen_png":True,
                "timing_ms":{"composer_until_script_completion":composer_elapsed,
                  "composer_export_until_next_planner_call":planner.export_elapsed_ms,
                  "mcp_tools_call_after_reopen":second_mcp_ms,
                  "toolbar_click_to_download_before":ui_before_ms,"toolbar_click_to_download_after":ui_after_ms},
                "local_model_requests":len(requests),"provider_quotes":0,"provider_uploads":0,"provider_submits":0,
                "external_cost_usd":0})
        except Exception:
            shared.save("diagnostic.json",{"phase":planner.phase,"calls":planner.calls,"requests":requests,"blocked":blocked})
            raise
        finally:
            await browser.close()
