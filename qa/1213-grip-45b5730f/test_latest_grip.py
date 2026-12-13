"""Replay the paid grip study through an external Skill and the native path tool."""

import asyncio
from collections import Counter
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit
from zipfile import ZipFile

from PIL import Image, ImageChops
from playwright.async_api import TimeoutError as BrowserTimeout, async_playwright, expect

from ComfyArt.api import bot_turns, mcp_commands, providers
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from conftest import write_settings
from package import SLUG, digest
from test_a_class_fullapp_e2e_911 import _bind_open_project, local_agent  # noqa: F401
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_e2e_create_entry_650 import _listing
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

ROOT = Path(__file__).resolve().parent
OUT = Path(os.environ["PATH_QA_OUT"])
BUNDLE = ROOT / "naive-grip-readability.zip"
BASELINE = os.environ["PATH_QA_MODE"] == "baseline"
EDIT_IN_UI = os.environ.get("PATH_QA_NODE_EDITOR") == "1"
TITLE = "今日续命縮覽握持修訂"
PROJECT = "native-grip-readability"
BRIEF = "請读取已安裝的今日續命技能，照原試畫在同一付費原件加上可編輯的袖口、掌形和指節。只导出一张最终的 1024×1024 原生 1× PNG。禁止生成媒体或报价。"
DONE = "已完成三條可編輯的輪廓並導出原生試畫。"
UNSUPPORTED = "此版本的工具拒絕了路徑，已保留比例基線。"
SOURCE_NAME = "archived-paid-original.png"
SOURCE_SHA = "7afb9e7d6ebb198c53b552a3db1a0fd77570bb035bd323e0c8b8aee1def0cbf1"
CONTROL_SHA = "a269ebe3d9febbd6cf84980ebc4fe767aac499fb9bad164bc4d5209079e7caba"
GRIP_SHA = "b002e42f30c7279e20577e4260e7e1d9a975fd5e9ea891ecf1c255e9c5fc31c9"
ARTBOARD_SIZE = (1024, 1024)
SIZE = {"width": 1024, "height": 1024}
CUP = (393, 390, 908, 801)
WORKER = (151, 570, 366, 793)
PRINT = (340, 152, 684, 266)
TARGET = (251, 646, 387, 787)
NEAR_HAND = (338, 704, 350, 716)
FAR_CONTACT = (355, 705, 373, 721)
PROTECTED = {"cup": CUP, "type": PRINT, "near_hand": NEAR_HAND}


def crop(rect):
    return {key: value / 1024 for key, value in zip(("left", "top", "right", "bottom"), rect, strict=True)}


def authored_shape(contour, frame):
    return {"kind": "path", "frame": frame,
            "segments": [{"op": op, "coords": coords} for op, *coords in contour["segments"]],
            "fill": contour["fill"], "stroke": contour["stroke"], "stroke_width": contour["stroke_width"]}


class Planner:
    def __init__(self, installed, recipe, contours, source):
        self.skill = installed
        self.recipe = recipe
        self.contours = contours
        self.source = source
        self.calls = []
        self.images = []
        self.paths = []
        self.frame = self.scale = self.final = self.refusal = None

    def ask(self, step, name, arguments):
        self.calls.append(name)
        return {"choices": [{"message": {"content": "", "tool_calls": [{
            "id": f"grip-call-{step}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
        }]}}]}

    def image(self, step, row):
        x, y, right, bottom = row["rect"]
        return self.ask(step, "place_image", {"id": self.source["id"], "frame": self.frame,
                         "x": x, "y": y, "width": right - x, "height": bottom - y, "crop": crop(row["crop"])})

    def respond(self, messages, step):
        if step == 0:
            return self.ask(step, "skill", {"action": "read", "id": self.skill})
        [row] = [row for row in messages if row.get("role") == "tool" and row.get("tool_call_id") == f"grip-call-{step - 1}"]
        text = row["content"]
        if step == 10 and BASELINE:
            assert "error" in text.lower() or "didn't finish" in text.lower(), text
            self.refusal = text
            return self.ask(step, "get_canvas", {})
        result = json.loads(text)
        if step == 1:
            assert result["id"] == self.skill and "contours.json" in result["instructions"]
            return self.ask(step, "skill", {"action": "read", "id": self.skill, "path": "recipe.json"})
        if step == 2:
            assert result["id"] == self.skill and json.loads(result["content"]) == self.recipe
            return self.ask(step, "skill", {"action": "read", "id": self.skill, "path": "contours.json"})
        if step == 3:
            assert result["id"] == self.skill and json.loads(result["content"]) == self.contours
            return self.ask(step, "get_canvas", {})
        if step == 4:
            [source] = [shape for shape in result["shapes"] if shape["type"] == "image"]
            assert source["id"] == self.source["id"] and source["url"] == self.source["url"]
            return self.ask(step, "create_frame", {**self.recipe["frame"], "x": 1400, "y": 0})
        if step == 5:
            self.frame = result["id"]
            return self.image(step, self.recipe["placements"][0])
        if step in (6, 7, 8):
            self.images.append(result["id"])
            if step < 8:
                return self.image(step, self.recipe["placements"][step - 5])
            return self.ask(step, "export_artboard", {"id": self.frame, **SIZE})
        if step == 9:
            self.scale = result
            assert result["id"] == self.frame and result["sha256"] == CONTROL_SHA
            return self.ask(step, "add_shape", authored_shape(self.contours[0], self.frame))
        if step == 11 and BASELINE:
            assert not [shape for shape in result["shapes"] if shape["type"] == "ca-shape"]
            return {"choices": [{"message": {"content": UNSUPPORTED}}]}
        if step in (10, 11, 12):
            assert result["id"].startswith("shape:")
            self.paths.append(result["id"])
            if step < 12:
                return self.ask(step, "add_shape", authored_shape(self.contours[step - 9], self.frame))
            return self.ask(step, "export_artboard", {"id": self.frame, **SIZE})
        if step == 13:
            self.final = result
            assert result["id"] == self.frame and result["status"] == "done"
            assert (result["width"], result["height"]) == ARTBOARD_SIZE
            return self.ask(step, "get_canvas", {"export_revisions_for": [self.frame]})
        assert step == 14
        assert result["export_revisions"][self.frame]["content_revision"] == self.final["content_revision"]
        return {"choices": [{"message": {"content": DONE}}]}



def local_transport(provider, app_url, monkeypatch):
    store = SqliteRunStore()
    previous = provider._request_json
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(provider, "_mcp_headers", providers.AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(provider, "_mcp_call_tool", LocalLlmProvider._mcp_call_tool.__get__(provider))

    async def transport(session, method, url, *, headers, json_body=None, timeout=120):
        address = urlsplit(url)
        if address.path != "/comfyart/mcp":
            assert address.hostname == "fake-llm"
            return await previous(session, method, url, headers=headers, json_body=json_body, timeout=timeout)
        async with session.post(urljoin(app_url, f"{address.path}?{address.query}"), headers=headers,
                                json=json_body, timeout=timeout) as response:
            assert response.ok, "The native MCP relay refused the local test request"
            return await response.json()

    monkeypatch.setattr(provider, "_request_json", transport)


async def local_page(browser, app_url, ws_forward, paid):
    context = await browser.new_context(viewport={"width": 1800, "height": 1100},
                                        service_workers="block", accept_downloads=True)
    origin = urlsplit(app_url).netloc

    async def boundary(route):
        access = urlsplit(route.request.url)
        if access.scheme in {"http", "https"} and access.netloc != origin:
            await route.abort()
        elif route.request.method == "POST" and "/wavespeed/run" in access.path:
            paid.append(access.path)
            await route.abort()
        else:
            await route.continue_()

    await context.route("**/*", boundary)
    await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
    page = await context.new_page()
    page.set_default_timeout(12000)
    await page.route("**/api/userdata?dir=*", _listing)
    await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
    return page


async def open_project(page, app_url, new=False):
    await page.goto(app_url + f"?project={PROJECT}" + ("&new=1" if new else ""))
    await page.locator(".lm-loader").wait_for(state="hidden", timeout=15000)
    await page.wait_for_function("() => !!window.__caEditor")
    assert (await _bind_open_project(page))[0] == PROJECT


async def import_from_wall(page, app_url):
    await page.goto(app_url + "?view=skills")
    await page.get_by_test_id("skills-create-menu").click()
    await page.get_by_test_id("skills-import").click()
    dialog = page.get_by_test_id("skill-import-dialog")
    await expect(dialog).to_be_visible()
    await page.get_by_test_id("skill-import-zip-input").set_input_files(str(BUNDLE))
    await expect(dialog).to_have_count(0, timeout=15000)
    await expect(page.get_by_test_id("skill-import-error")).to_have_count(0)
    await page.keyboard.press("Escape")
    card = page.get_by_test_id("skills-wall-card").filter(has_text=TITLE)
    await expect(card).to_have_count(1)
    skill = await card.get_attribute("data-skill")
    assert skill == SLUG or skill.startswith(SLUG + "-")
    return skill


async def download(page, app_url, source):
    url = urljoin(app_url, source)
    assert urlsplit(url).netloc == urlsplit(app_url).netloc
    response = await page.request.get(url, max_redirects=0)
    assert response.ok
    return await response.body()


async def mcp(page, app_url, name, args):
    url = urljoin(app_url, f"/api/comfyart/mcp?project={PROJECT}")
    response = await page.request.post(url, data={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                  "params": {"name": name, "arguments": args}}, timeout=35000)
    assert response.ok
    result = (await response.json())["result"]
    assert not result.get("isError"), name
    return json.loads(result["content"][0]["text"])


async def artifact(page, app_url, receipt):
    data = await download(page, app_url, receipt["url"])
    assert digest(data) == receipt["sha256"]
    with Image.open(BytesIO(data)) as image:
        assert image.format == "PNG" and image.size == ARTBOARD_SIZE
    return data


async def toolbar_export(page, frame, app_url):
    await mcp(page, app_url, "focus", {"ids": [frame]})
    await page.get_by_title("Export Artboard", exact=True).click()
    dialog = page.locator(".ca-modal__card").filter(has_text="Export Options")
    one = dialog.get_by_role("button", name="1x", exact=True)
    await one.click()
    await expect(one).to_have_attribute("data-on", "true")
    async with page.expect_download() as pending:
        await dialog.get_by_role("button", name="Export", exact=True).click()
    return Path(await (await pending.value).path()).read_bytes()


async def sources_from_reference(page, app_url, source_data):
    await page.get_by_test_id("project-reference-toggle").click()
    shelf = page.get_by_test_id("project-references")
    results = []
    for name, original, mime, attach in source_data:
        await shelf.get_by_test_id("project-reference-file").set_input_files({
            "name": name, "mimeType": mime, "buffer": original,
        })
        card = shelf.get_by_test_id("project-reference-card").filter(has_text=name)
        await expect(card).to_be_visible()
        if attach:
            await card.get_by_test_id("project-reference-attach").click()
            await page.locator('[data-testid="composer-capsule"][data-loose]').get_by_test_id("user-ref-chip").wait_for()
        await card.get_by_test_id("project-reference-menu").click()
        await page.get_by_role("button", name="Place on canvas", exact=True).click()
        handle = await page.wait_for_function("""name => {
            const editor = window.__caEditor;
            for (const shape of editor.getCurrentPageShapes()) {
              if (shape.type !== 'image') continue;
              const asset = editor.getAsset(shape.props.assetId);
              if (asset?.props.name === name) return {id: shape.id, asset: asset.id, url: asset.props.src};
            }
            return null;
        }""", arg=name)
        source = await handle.json_value()
        assert await download(page, app_url, source["url"]) == original
        results.append(source)
    await page.get_by_test_id("project-reference-toggle").click()
    return results


async def compose(page, installed, source):
    composer = page.locator(".ca-composer__input")
    await composer.fill("/今日")
    option = page.get_by_test_id("slash-menu").locator(f'button[data-skill="{installed}"]')
    await expect(option).to_be_visible(timeout=15000)
    await option.click()
    await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(TITLE)
    await composer.fill(BRIEF)
    await expect(page.locator('button[data-slot="send"]')).to_be_enabled()
    async with page.expect_response(lambda response: response.url.endswith("/send")) as sent:
        await composer.press("Enter")
    response = await sent.value
    assert response.ok and response.request.post_data_json["skill_id"] == installed
    assert [ref["src"] for ref in response.request.post_data_json["refs"]] == [source["url"]]


async def store_for(page, app_url):
    return json.loads(await download(page, app_url, f"/api/comfyart/projects/{PROJECT}"))["document"]["store"]


def check_layers(store, planner):
    frame = store[planner.frame]
    assert frame["type"] == "frame" and tuple(frame["props"][dim] for dim in ("w", "h")) == ARTBOARD_SIZE
    source = store[planner.source["id"]]
    asset = store[planner.source["asset"]]
    assert source["parentId"].startswith("page:") and source["props"]["assetId"] == planner.source["asset"]
    assert asset["props"]["src"] == planner.source["url"] and tuple(asset["props"][dim] for dim in ("w", "h")) == ARTBOARD_SIZE
    children = sorted((shape for shape in store.values() if shape.get("parentId") == planner.frame),
                      key=lambda shape: shape["index"])
    children = [shape["id"] for shape in children]
    assert children == [*planner.images, *planner.paths]
    for key, placement in zip(planner.images, planner.recipe["placements"], strict=True):
        shape = store[key]
        assert shape["type"] == "image" and shape["props"]["assetId"] == planner.source["asset"]
        args = crop(placement["crop"])
        assert shape["props"]["crop"] == {"topLeft": {"x": args["left"], "y": args["top"]},
                                           "bottomRight": {"x": args["right"], "y": args["bottom"]}}
    vectors = []
    for key, contour in zip(planner.paths, planner.contours[:len(planner.paths)], strict=True):
        row = store[key]
        assert row["type"] == "ca-shape" and row["props"]["kind"] == "path"
        props = row["props"]
        assert props["d"].startswith("M ") and props["fill"] == contour["fill"]
        assert props["stroke"] == contour["stroke"] and props["strokeWidth"] == contour["stroke_width"]
        vectors.append({"type": row["type"], "kind": props["kind"], "path": props["d"],
                        "position": [row["x"], row["y"]], "size": [props["w"], props["h"]],
                        "stroke_width": props["strokeWidth"]})
    return vectors


def pixel_proof(base, final, original):
    with Image.open(BytesIO(base)) as base_png, Image.open(BytesIO(final)) as final_png:
        blank, inked = base_png.convert("RGB"), final_png.convert("RGB")
    assert blank.size == inked.size == ARTBOARD_SIZE
    difference = ImageChops.difference(blank, inked)
    bounds = difference.getbbox()
    assert bounds is not None
    x0, y0, x1, y1 = bounds
    assert 320 <= x0 < x1 <= 380 and 695 <= y0 < y1 <= 737, bounds
    for region in PROTECTED.values():
        assert difference.crop(region).getbbox() is None
    r, g, b = difference.split()
    changed = ImageChops.lighter(ImageChops.lighter(r,g),b)
    changed_count = sum(changed.histogram()[1:])
    with Image.open(BytesIO(original)) as source_png:
        original_rgb = source_png.convert("RGB")
    for region in (CUP, PRINT):
        assert original_rgb.crop(region).tobytes() == inked.crop(region).tobytes()

    def ink_height(image, selection):
        patch = image.crop(selection).convert("L")
        band = patch.point(lambda grey: 255 if grey < 75 else 0).getbbox()
        return band[3] - band[1]

    assert (ink_height(original_rgb, CUP), ink_height(original_rgb, WORKER)) == (388, 193)
    heights = [ink_height(inked, CUP), ink_height(inked, TARGET)]
    assert heights == [388,121]
    dark = [sum(image.crop(FAR_CONTACT).convert("L").histogram()[:75]) for image in (blank,inked)]
    assert dark[1] > dark[0], dark
    return {"changed_pixels": changed_count, "changed_xyxy": difference.getbbox(), "protected_pixel_changes": {key:0 for key in PROTECTED},
            "cup_and_worker_ink_heights": heights, "cup_to_worker_ratio": heights[0]/heights[1],
            "far_contact_dark_pixels": {"before":dark[0],"after":dark[1]}}


async def list_shape_schema(page, app_url):
    endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={PROJECT}")
    response = await page.request.post(endpoint, data={"jsonrpc":"2.0","id":1000,"method":"tools/list"})
    assert response.ok
    [schema] = [item["inputSchema"] for item in (await response.json())["result"]["tools"] if item["name"] == "add_shape"]
    return schema


def malformed_shapes(frame):
    start = {"op":"M", "coords":[10,10]}
    line = {"op":"L", "coords":[20,20]}
    common = {"kind":"path","frame":frame}
    probes = {
        "missing_segments": {},
        "empty_segments": {"segments":[]},
        "no_drawable_segment": {"segments":[start,{"op":"Z","coords":[]}]},
        "extra_segment_field": {"segments":[start,{**line,"note":"author text"}]},
        "unsupported_op": {"segments":[start,{"op":"A","coords":[20,20]}]},
        "wrong_coordinate_count": {"segments":[start,{"op":"C","coords":[20,20]}]},
        "does_not_begin_with_move": {"segments":[line,line]},
        "coordinate_above_bound": {"segments":[start,{"op":"L","coords":[1_000_001,20]}]},
        "too_many_segments": {"segments":[start]+[line]*128},
        "stroke_width_negative": {"segments":[start,line],"stroke_width":-1},
    }
    return {label:{**common,**args} for label,args in probes.items()}


async def validation_and_compatibility(page, app_url, frame):
    schema = await list_shape_schema(page, app_url)
    assert schema["properties"]["kind"]["enum"] == ["rect","ellipse","polygon","star","path"]
    segment = schema["properties"]["segments"]
    assert (segment["minItems"], segment["maxItems"]) == (2,128)
    assert not segment["items"]["additionalProperties"]
    assert segment["items"]["required"] == ["op","coords"]
    assert schema["required"] == ["kind"]
    endpoint = urljoin(app_url, f"/api/comfyart/mcp?project={PROJECT}")
    shape_keys = "() => window.__caEditor.getCurrentPageShapes().map(shape => shape.id)"
    before = await page.evaluate(shape_keys)
    probes = malformed_shapes(frame)
    for index,(name,args) in enumerate(probes.items(),1001):
        response = await page.request.post(endpoint, data={"jsonrpc":"2.0","id":index,"method":"tools/call",
            "params":{"name":"add_shape","arguments":args}}, timeout=35000)
        assert response.ok and (await response.json())["result"]["isError"], name
        assert await page.evaluate(shape_keys) == before, name
    primitives = []
    for kind in ["rect","ellipse","polygon","star"]:
        reply = await mcp(page, app_url, "add_shape", {"kind":kind,"x":10,"y":20})
        primitives.append(reply["id"])
    variant_props = await page.evaluate("""ids => ids.map(id => {
        const {x,y,props} = window.__caEditor.getShape(id);
        return [props.kind,x,y,props.w,props.h,props.d];
    })""",primitives)
    assert variant_props == [[kind,10,20,200,200,""] for kind in ["rect","ellipse","polygon","star"]]
    await mcp(page, app_url, "delete_shapes", {"ids":primitives})
    assert await page.evaluate(shape_keys) == before
    open_path = await mcp(page, app_url, "add_shape", {"kind":"path","frame":frame,
        "segments":[{"op":"M","coords":[12,18]},{"op":"L","coords":[36,18]}]})
    observed = await page.evaluate("""id => {
        const shape = window.__caEditor.getShape(id);
        return {parent:shape.parentId,x:shape.x,y:shape.y,width:shape.props.w,height:shape.props.h,
                path:shape.props.d,fill:shape.props.fill,stroke:shape.props.stroke,stroke_width:shape.props.strokeWidth};
    }""", open_path["id"])
    assert observed == {"parent":frame,"x":12,"y":18,"width":24,"height":1,"path":"M 0 0 L 1 0",
                        "fill":"#00000000","stroke":"#333333","stroke_width":2}
    await mcp(page, app_url, "delete_shapes", {"ids":[open_path["id"]]})
    assert await page.evaluate(shape_keys) == before
    return {"schema":schema,"invalid_paths_rejected_individually_before_shape_change":list(probes),
            "ordinary_primitives_unchanged":["rect","ellipse","polygon","star"],
            "unstyled_path_before_removal": {key:value for key,value in observed.items() if key!="parent"},
            "unstyled_path_removed_without_changing_original_shapes":True}

async def edit_and_undo_path(page, app_url, identity):
    signature = """id => {
        const shape = window.__caEditor.getShape(id);
        return [shape.x, shape.y, shape.props.w, shape.props.h, shape.props.d];
    }"""
    prior = await page.evaluate(signature, identity)
    await mcp(page, app_url, "focus", {"ids": [identity]})
    element = page.locator(f'[data-shape-id="{identity}"]')
    await expect(element).to_be_visible(timeout=6000)
    bounds = await element.bounding_box()
    assert bounds is not None
    await page.mouse.move(bounds["x"] + bounds["width"] / 2, bounds["y"] + bounds["height"] / 2)
    await page.keyboard.down("Control")
    try:
        await page.mouse.wheel(0,-280)
        await page.mouse.wheel(0,-280)
    finally:
        await page.keyboard.up("Control")
    await page.wait_for_timeout(250)
    await page.keyboard.press("Enter")
    nodes = page.locator(".ca-pathedit__node")
    try:
        await nodes.first.wait_for(state="visible", timeout=2500)
    except BrowserTimeout:
        bounds = await element.bounding_box()
        assert bounds is not None
        await page.mouse.dblclick(bounds["x"] + bounds["width"] / 2, bounds["y"] + bounds["height"] / 2)
        await nodes.first.wait_for(state="visible", timeout=6000)
    node_count = await nodes.count()
    assert node_count >= 2
    handles = await page.locator(".ca-pathedit__handle").count()
    assert handles > 0
    await page.screenshot(path=OUT/"native-path-node-editor.jpg",type="jpeg",quality=87,animations="disabled")

    hit = await nodes.evaluate_all("""elements => {
        for (const [index,node] of elements.entries()) {
            const bound = node.getBoundingClientRect();
            for (const dx of [0.5,0.2,0.8]) {
                for (const dy of [0.5,0.2,0.8]) {
                    const x = bound.x + bound.width * dx;
                    const y = bound.y + bound.height * dy;
                    if (document.elementFromPoint(x,y) === node) return {index,x,y};
                }
            }
        }
        return null;
    }""")
    assert hit is not None, "No visible native SVG anchor accepted pointer events"
    await page.mouse.move(hit["x"],hit["y"])
    await page.mouse.down()
    await page.mouse.move(hit["x"]+18,hit["y"]-12,steps=6)
    await page.mouse.up()
    try:
        await page.wait_for_function("""([id,d]) => window.__caEditor.getShape(id).props.d !== d""",
                                     arg=[identity,prior[4]],timeout=6000)
    except BrowserTimeout:
        after = await page.evaluate(signature,identity)
        (OUT/"native-node-diagnostic.json").write_text(json.dumps({
            "pointer_hit":hit,"visible_nodes":node_count,"visible_handles":handles,
            "path_content_changed":after!=prior,
        },indent=2)+"\n")
        raise
    await page.keyboard.press("Escape")
    for undo_actions in range(1,5):
        await page.keyboard.press("Control+z")
        if await page.evaluate(signature,identity)==prior:
            break
    else:
        raise AssertionError("The real UI node drag did not undo to the original editable path")
    return {"visible_native_anchor_nodes":node_count, "visible_native_bezier_handles":handles,
            "real_pointer_drag_changed_path":True,"keyboard_undo_restored_original_path":True,
            "undo_keyboard_actions":undo_actions}


def receipt(bundle, planner, terminal, mode, raw):
    head, tree, dist = os.environ["PATH_QA_PINS"].split()
    return {"app_pins":{"head":head,"tree":tree,"dist":dist},"mode":mode,"skill_zip_sha256":digest(bundle),
            "paid_original_sha256":SOURCE_SHA,"scale_control_sha256":CONTROL_SHA,
            "native_png_sha256":digest(raw),"output_size":ARTBOARD_SIZE,"composer_terminal":terminal,
            "planner_tool_counts":Counter(planner.calls),"direction_selected_in_historic_project":False,
            "new_quotes":0,"new_provider_submits":0,"new_usd":0}


async def test_grip_paths_via_external_skill(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    data = Path(os.environ["PATH_QA_SOURCE"]).read_bytes()
    assert digest(data)==SOURCE_SHA
    with Image.open(BytesIO(data)) as image:
        assert image.format=="PNG" and image.size==ARTBOARD_SIZE
    bundle = BUNDLE.read_bytes()
    with ZipFile(BUNDLE) as archive:
        assert set(archive.namelist()) == {f"{SLUG}/{name}" for name in ("SKILL.md","recipe.json","contours.json")}
        recipe_bytes = archive.read(f"{SLUG}/recipe.json")
        contour_bytes = archive.read(f"{SLUG}/contours.json")
    assert recipe_bytes == (ROOT/"recipe.json").read_bytes() and contour_bytes == (ROOT/"contours.json").read_bytes()
    recipe, contours = json.loads(recipe_bytes), json.loads(contour_bytes)
    provider, state = local_agent
    write_settings(**{"enable-mcp":True,"memory-enabled":False,"proactive-memory":False,
                      "proactive-skills":False,"proactive-review":False})
    local_transport(provider, app_url, monkeypatch)
    terminal = []
    broadcast_original = bot_turns.broadcast

    def observe(event, value):
        if event=="turn_done":
            terminal.append({"status":value["status"],"self_check":value["self_check"]})
        return broadcast_original(event,value)

    monkeypatch.setattr(bot_turns,"broadcast",observe)
    paid = []
    async with async_playwright() as driver:
        browser = await driver.chromium.launch(executable_path=os.environ["PATH_QA_CHROMIUM"])
        try:
            page = await local_page(browser,app_url,ws_forward,paid)
            installed = await import_from_wall(page,app_url)
            await open_project(page,app_url,new=True)
            [source] = await sources_from_reference(page,app_url,((SOURCE_NAME,data,"image/png",True),))
            planner = Planner(installed,recipe,contours,source)
            errors = []
            def respond(messages,step):
                try:
                    return planner.respond(messages,step)
                except (AssertionError, KeyError, ValueError, StopIteration) as error:
                    errors.append(f"{step}: {type(error).__name__} {error}")
                    raise
            state["respond"] = respond
            await compose(page,installed,source)
            for _ in range(200):
                if terminal or errors:
                    break
                await asyncio.sleep(.2)
            assert not errors, errors
            assert terminal and terminal[-1]["status"]=="done", terminal
            assert planner.scale is not None
            blank = await artifact(page,app_url,planner.scale)
            assert digest(blank)==CONTROL_SHA
            expected = [planner.frame,source["id"],*planner.images,*planner.paths]
            for _ in range(90):
                saved = await store_for(page,app_url)
                if all(key in saved for key in expected):
                    break
                await asyncio.sleep(.15)
            else:
                raise AssertionError("The native layers did not persist")
            vectors = check_layers(saved,planner)
            if BASELINE:
                assert planner.refusal and not vectors and planner.final is None
                schema = await list_shape_schema(page,app_url)
                assert "path" not in schema["properties"]["kind"]["enum"]
                assert not paid and not mock_ws["quotes"] and not mock_ws["submits"]
                report = receipt(bundle,planner,terminal[-1],"predecessor_unsupported",blank)
                report.update({"first_path_refused":True,"no_path_mutation":True,"scale_control_unchanged":True,
                               "reported_tool_error":planner.refusal})
                (OUT/"receipt.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
                return

            assert len(vectors)==3 and planner.final is not None
            final = await artifact(page,app_url,planner.final)
            assert final != blank
            (OUT/"native-grip-1024.png").write_bytes(final)
            (OUT/"ratio-control-1024.png").write_bytes(blank)
            if terminal[-1]["self_check"].get("exported_artboards") != 1:
                (OUT/"terminal-diagnostic.json").write_text(json.dumps(terminal[-1],ensure_ascii=False,indent=2)+"\n")
            assert terminal[-1]["self_check"]["exported_artboards"]==1
            assert terminal[-1]["self_check"]["generated"]==0
            measurement = pixel_proof(blank,final,data)
        finally:
            await browser.close()

        ws_forward.clear()
        mcp_commands._pages.clear()
        cold = await driver.chromium.launch(executable_path=os.environ["PATH_QA_CHROMIUM"])
        try:
            page = await local_page(cold,app_url,ws_forward,paid)
            await open_project(page,app_url)
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))",
                                         arg=expected,timeout=15000)
            assert check_layers(await store_for(page,app_url),planner)==vectors
            assert await download(page,app_url,source["url"])==data
            assert await page.evaluate("""ids => ids.every(id => {
                const editor = window.__caEditor;
                const shape = editor.getShape(id);
                return editor.getShapeUtil(shape).canEdit(shape);
            })""", planner.paths)
            node_edit = await edit_and_undo_path(page,app_url,planner.paths[1]) if EDIT_IN_UI else None
            check = {"scope": "Cold reopen of three actual retained vector paths"}
            restored = await mcp(page,app_url,"export_artboard",{"id":planner.frame,**SIZE})
            assert restored["content_revision"]==planner.final["content_revision"]
            cold_mcp = await artifact(page,app_url,restored)
            cold_toolbar = await toolbar_export(page,planner.frame,app_url)
            (OUT/"cold-mcp-1024.png").write_bytes(cold_mcp)
            (OUT/"cold-toolbar-1024.png").write_bytes(cold_toolbar)
            assert cold_mcp == cold_toolbar == final
            await mcp(page,app_url,"focus",{"ids":[source["id"],planner.frame]})
            await page.wait_for_function("""ids => ids.every(id => {
                const image = document.querySelector('[data-shape-id="' + CSS.escape(id) + '"] img.tl-image');
                return image?.complete && image.naturalWidth > 0;
            })""",arg=[source["id"],*planner.images])
            await page.screenshot(path=OUT/"cold-native-grip.png",animations="disabled")
            await mcp(page, app_url, "focus", {"ids": [planner.frame]})
            await page.wait_for_timeout(600)
            await page.screenshot(path=OUT/"cold-native-artboard.png",animations="disabled")
        finally:
            await cold.close()

    assert not paid and not mock_ws["quotes"] and not mock_ws["submits"]
    record = receipt(bundle,planner,terminal[-1],"candidate_external_skill",final)
    record.update({"native_path_layers":vectors,"cold_path_editability_confirmed":True,
                   "paid_original_asset_persisted_exact":True,"same_cold_mcp_and_toolbar_png":True,
                   "matches_previous_static_study": None,"live_model":False,"planner":"scripted local fixture","protected_regions":measurement,
                   "validation_and_compatibility":check,"native_node_editor":node_edit})
    (OUT/"receipt.json").write_text(json.dumps(record,ensure_ascii=False,indent=2)+"\n")
    patch_box = (314,695,380,737)
    panels = [Image.open(BytesIO(raw)).convert("RGB").crop(patch_box) for raw in (blank,final)]
    sheet = Image.new("RGB",(396+12,126),"#f1efe9")
    for i,panel in enumerate(panels):
        sheet.paste(panel.resize((198,126),Image.Resampling.NEAREST),(i*210,0))
    sheet.save(OUT/"grip-pixel-detail.png")
