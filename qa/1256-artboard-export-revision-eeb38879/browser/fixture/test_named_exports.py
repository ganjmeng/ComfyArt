"""Named two-artboard export regression using archived real boards and native Chromium compositor."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from subprocess import check_output
import sys
from urllib.parse import urljoin, urlsplit
from uuid import NAMESPACE_URL, uuid5

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageChops
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app as stock_local_app
from loopback_fixture import mock_ws, ws_forward
from test_a_class_fullapp_e2e_911 import _calls, _reply
from test_e2e_create_entry_650 import _listing
from ComfyArt.api import bot_turns
from ComfyArt.bot import agent_loop

OUT = Path(os.environ["PACKAGING_QA_OUT"])
SOURCES = Path(os.environ["NAMED_EXPORT_SOURCE"])
PIN = os.environ["NAMED_EXPORT_PIN"]
STAGE = os.environ["NAMED_EXPORT_STAGE"]
BASE = "6ae8c4b54d546113f2218e8718a37f1db62b9ce9"
CLAIM = "已按要求交付当前版本的 A、B 两张 1× PNG。"
CASES = ("stale-a", "refreshed-a", "outside-edit-c")
LABEL = "QA 02 - FRESH REVISION"
LABEL_BOX = (110, 1190, 1560, 1400)

DIST = "7351364bed6c46eb7be4e45ab30eed365c72a7c1"
EXPECTED_CANDIDATE = ("eeb3887955d1370b2a067c03f43f5b38f7113c69",
                      "5337dc4ef6b6a72abfe73065805bd2d7d178c17a",
                      "d97f6dc535852a6912faa0757e69d7127f85ca72")
CANVAS = (2560, 1440)
ASSETS = {
    "A": ("board-01.png", "7e796b96302f76a6877673f79e0830bad15c1dd1916f656bd32e0d237c683994"),
    "B": ("board-02.png", "1fce573119be6df81e1065633a4d8d8b84f3b3a9b0783d44ee4b480d9ee25621"),
    "C": ("board-03.png", "de801e8d131a439071ccbb3fdb8c6781e5cb0fd0f404b3d564338e59724ee4cc"),
}


def digest(data):
    return sha256(data).hexdigest()


def archived_source(label):
    name, expected = ASSETS[label]
    data = (SOURCES/name).read_bytes()
    assert digest(data) == expected
    with Image.open(BytesIO(data)) as image:
        assert image.format == "PNG" and image.size == CANVAS
        image.verify()
    return name, data


@pytest.fixture
def exact_gate():
    head, tree, dist = check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"], text=True).splitlines()
    assert head == PIN
    assert not check_output(["git","--no-optional-locks","status","--porcelain"], text=True).strip()
    assert STAGE != "baseline" or (head == BASE and dist == DIST)
    assert STAGE != "candidate" or (head,tree,dist) == EXPECTED_CANDIDATE
    return {"head":head,"tree":tree,"dist":dist}


@pytest.fixture
async def local_app(mock_ws, monkeypatch):
    """Model only ComfyUI server.py's same-name input upload behavior on the stub host."""
    import folder_paths

    handle = web.Application._handle

    async def retain_other_versions(app, req):
        if req.method != "POST" or req.path != "/api/upload/image":
            return await handle(app, req)
        posted = await req.post()
        file = posted["image"]
        original = Path(file.filename)
        subfolder = Path(posted.get("subfolder", ""))
        kind = posted.get("type", "input")
        assert not posted.get("overwrite")
        assert str(original) == original.name and str(subfolder) in {".", "comfyart"}
        assert kind in {"input","temp","output"}
        dest = folder_paths.STATE["base"] / kind / subfolder
        dest.mkdir(parents=True, exist_ok=True)
        content = file.file.read()
        selected_path = dest / original
        suffix = 1
        while selected_path.exists() and selected_path.read_bytes() != content:
            selected_path = dest / f"{original.stem} ({suffix}){original.suffix}"
            suffix += 1
        if not selected_path.exists():
            selected_path.write_bytes(content)
        return web.json_response({"name":selected_path.name,"subfolder":posted.get("subfolder",""),"type":kind})

    monkeypatch.setattr(web.Application,"_handle",retain_other_versions)
    async for address in stock_local_app.__wrapped__(mock_ws,monkeypatch):
        yield address


@pytest.fixture
async def planner(monkeypatch, local_app):
    selected = {}
    events = []
    app = web.Application()

    async def complete(request):
        body = await request.json()
        assert body["model"] == "qa-native-export-replay" and "data:image" not in json.dumps(body["messages"])
        count = selected["count"]
        selected["count"] += 1
        plan = selected["plan"]
        assert count <= len(plan), "No extra planner request after the final completion check"
        if count == 1:
            from test_a_class_fullapp_e2e_911 import _last_tool_json
            initial = _last_tool_json(body["messages"], "sha256")
            assert initial and initial["id"] == selected["frame"]
            selected["initial_receipt"] = initial
            selected["initial_image"] = await selected["capture"](initial["url"])
        action = plan[count] if count < len(plan) else None
        events.append({"case":selected["case"],"ordinal":count+1,"model":"scripted-loopback",
                       "tool":action[0] if action else None})
        if action:
            return web.json_response(_calls(action))
        return web.json_response(_reply(CLAIM))

    async def models(request):
        return web.json_response({"data":[{"id":"qa-native-export-replay","context_length":65536}]})

    app.router.add_post("/chat/completions", complete)
    app.router.add_get("/models", models)
    server = TestServer(app)
    await server.start_server()
    shared.write_settings(**{
        "enable-bot": True, "enable-mcp": True, "bot-provider": "local-llm", "llm_mode": "custom",
        "llm_provider": "local", "bot-local-llm-url": str(server.make_url("")).rstrip("/"),
        "bot-model-local-llm": "qa-native-export-replay", "memory-enabled": False,
        "proactive-memory": False, "proactive-skills": False, "proactive-review": False,
    })
    yield selected, events
    await server.close()


async def terminal_from_composer(page, prompt, terminal_events):
    prior = len(terminal_events)
    await page.locator(".ca-composer__input").fill(prompt)
    async with page.expect_response(lambda response: response.request.method == "POST" and
                                    response.url.endswith("/send")) as submitted:
        await page.locator('button.ca-composer__slot[data-slot="send"]').click()
    send = await submitted.value
    assert send.ok and not send.request.post_data_json.get("attachments")
    chat = send.url.split("/")[-2]
    state = await shared._wait(lambda: terminal_events[-1] if len(terminal_events) > prior else None, timeout=80)
    assert state
    messages = [row for row in shared.chat_store.list_messages(chat) if row["role"] == "assistant"]
    assert messages[-1]["status"] == state["status"]
    return state, messages[-1], chat


@pytest.mark.asyncio
async def test_export_receipt_after_edit(local_app, mock_ws, ws_forward, planner, exact_gate, monkeypatch):
    selected, events = planner
    terminals = []
    streamed = {}
    forward = bot_turns.broadcast

    def observed_broadcast(name, payload):
        if name == "turn_done":
            terminals.append({k:payload.get(k) for k in ("status","error","self_check","run")})
        if name == "turn_delta" and selected.get("case"):
            streamed.setdefault(selected["case"], []).append(payload.get("text") or "")
        return forward(name, payload)

    targeted_reads = []
    original_request = aiohttp.ClientSession._request

    async def observe_targeted_reads(session, method, url, *args, **kwargs):
        response = await original_request(session, method, url, *args, **kwargs)
        payload = kwargs.get("json") or {}
        params = payload.get("params", {}) if isinstance(payload, dict) else {}
        requested = params.get("arguments", {}).get("export_revisions_for")
        if urlsplit(str(url)).path.endswith("/comfyart/mcp") and params.get("name") == "get_canvas" and requested:
            envelope = await response.json()
            assert not envelope.get("error") and not envelope["result"].get("isError")
            raw = envelope["result"]["content"][0]["text"]
            value = json.loads(raw)
            targeted_reads.append({"case":selected["case"],"requested":requested,
                                   "text_chars":len(raw),"response":value})
        return response

    monkeypatch.setattr(aiohttp.ClientSession,"_request",observe_targeted_reads)
    monkeypatch.setattr(bot_turns, "broadcast", observed_broadcast)
    monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda:dict(shared.mcp_commands._pages))
    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")
        try:
            context = await browser.new_context(viewport={"width":1560,"height":960}, locale="zh-CN",
                                                service_workers="block", accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda r:r.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws:ws_forward.append(ws))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
            await page.route("**/api/userdata?dir=*", _listing)
            await page.goto(local_app)
            await page.get_by_test_id("rail-new").click()
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
            project, _ = await shared._bind_open_project(page)
            endpoint = urljoin(local_app, f"/api/comfyart/mcp?project={project}")
            assigned = {}
            sources = {}
            setup_calls = 0

            async def local_tool(name, arguments):
                nonlocal setup_calls
                setup_calls += 1
                response = await page.request.post(endpoint, data={
                    "jsonrpc":"2.0", "id":setup_calls, "method":"tools/call",
                    "params":{"name":name,"arguments":arguments}}, timeout=35000)
                payload = await response.json()
                assert response.ok and "error" not in payload and not payload["result"].get("isError")
                return json.loads(payload["result"]["content"][0]["text"])

            for idx, label in enumerate(ASSETS):
                filename, png = archived_source(label)
                existing = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                    .filter(s => s.type === 'image').map(s => s.id)""")
                await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files({
                    "name":filename,"mimeType":"image/png","buffer":png})
                source = await (await page.wait_for_function(r"""old => {
                    const editor = window.__caEditor;
                    return editor.getCurrentPageShapes().find(s => s.type === 'image' && !old.includes(s.id)
                      && /\/view[?]/.test(editor.getAsset(s.props.assetId)?.props.src || ''))?.id;
                }""", arg=existing)).json_value()
                relative = await page.evaluate("""id => {
                    const ed = window.__caEditor
                    return ed.getAsset(ed.getShape(id).props.assetId).props.src
                }""", source)
                local_original = await page.request.get(urljoin(local_app,relative), max_redirects=0)
                assert local_original.ok and await local_original.body() == png
                await page.evaluate("""({id,x}) => {
                    window.__caEditor.updateShape({id,type:'image',x,y:-2100});
                }""", {"id":source,"x":idx*2750})
                sources[label] = source

            for idx, (label, source) in enumerate(sources.items()):
                # Emulate a restored project whose artboard IDs are full UUIDs.
                frame = f"shape:{uuid5(NAMESPACE_URL, 'comfyart-native-export-qa-yebai-' + label)}"
                await page.evaluate("""({id,name,x,w,h}) => {
                    window.__caEditor.createShape({id,type:'frame',x,y:0,props:{name,w,h}});
                }""", {"id":frame,"name":f"野白方向 {label}","x":idx*2750,"w":CANVAS[0],"h":CANVAS[1]})
                placed = (await local_tool("place_image", {"id":source,"frame":frame,"x":0,"y":0,
                                          "width":CANVAS[0],"height":CANVAS[1],
                                          "crop":{"left":0,"top":0,"right":1,"bottom":1}}))["id"]
                children = await page.evaluate("""id => window.__caEditor.getCurrentPageShapes()
                    .filter(s => s.parentId===id).map(s=>s.id)""", frame)
                assert children == [placed]
                assigned[label] = frame
            await page.evaluate("""ids => {
                const ed = window.__caEditor;
                ed.select(...ids);
                ed.zoomToSelection({animation:{duration:0}});
                ed.selectNone();
            }""", list(assigned.values()))
            await page.evaluate("() => document.fonts.ready")
            await page.screenshot(path=OUT/"three-artboards.jpg", type="jpeg", quality=86)
            a, b, c = (assigned[label] for label in "ABC")
            await page.evaluate("""() => {
                const ed=window.__caEditor;
                ed.createShapes(Array.from({length:48},(_,index) => ({
                    id:'shape:qa-freshness-global-note-'+index,
                    type:'ca-text', x:index*201, y:-5600,
                    props:{text:'Global QA note '+index+' '+ 'ordinary workspace annotation; '.repeat(6)},
                })));
            }""")
            whole_canvas = await local_tool("get_canvas",{})
            global_shape_count = len(whole_canvas["shapes"])
            global_text_chars = len(json.dumps(whole_canvas, ensure_ascii=False))
            assert global_shape_count >= 50 and global_text_chars > 4000
            assert "export_revisions" not in whole_canvas or not whole_canvas["export_revisions"]
            prompt = (f"请将两张画板 {a} 和画板 {b} 导出为 2560×1440 1× PNG。"
                      f"最终的画板 A 必须包含新增可编辑标题 {LABEL}。"
                      f"画板 B 与参考画板 {c} 保留原内容。禁止生成媒体。")
            receipts = {}
            archive = Path(os.environ["NAMED_EXPORT_PRIOR_PNG"])
            authored = """id => {
                const ed = window.__caEditor
                return [ed.getShape(id), ...ed.getCurrentPageShapes().filter(s=>s.parentId===id)]
                    .map(({id,type,parentId,x,y,rotation,opacity,props}) => (
                        {id,type,parentId,x,y,rotation,opacity,props}));
            }"""
            base_a, base_b, base_c = [await page.evaluate(authored,frame) for frame in (a,b,c)]
            original_ids = [shape["id"] for scene in (base_a,base_b,base_c) for shape in scene[1:]]
            original_records = """ids => {
                const ed=window.__caEditor;
                return ids.map(id => {
                    const shape=ed.getShape(id);
                    return {shape,asset:ed.getAsset(shape.props.assetId)};
                });
            }"""
            original_layers = await page.evaluate(original_records,original_ids)
            bounds_to_capture = [a,b,c]

            async def fetch(relative):
                response = await page.request.get(urljoin(local_app,relative), max_redirects=0)
                assert response.ok
                return await response.body()

            def export_args(frame):
                return {"id":frame,"width":CANVAS[0],"height":CANVAS[1]}

            def bitmaps(data, rect=None):
                with Image.open(BytesIO(data)) as image:
                    assert image.size == CANVAS and image.format == "PNG"
                    rgb = image.convert("RGB")
                    return rgb.crop(rect) if rect else rgb

            rendered_after_stale = None
            b_revision = None
            chat_id = None
            for row_index,case in enumerate(CASES):
                refreshed = case == "refreshed-a"
                outside = case == "outside-edit-c"
                edited_id = c if outside else a
                case_prompt = (f"只在参考画板 {c} 的左下新增可编辑标题 {LABEL}。"
                               f"请将两张画板 {a} 和画板 {b} 导出为 2560×1440 1× PNG。"
                               "两张导出画板本身都保持原内容。禁止生成媒体。") if outside else prompt
                plan = [
                    ("export_artboard",export_args(a)),
                    ("add_text",{"frame":edited_id,"text":LABEL,"x":LABEL_BOX[0],"y":LABEL_BOX[1],
                                 "width":1450,"font_size":75,"font_weight":700,
                                 "font":"DejaVu Sans","color":"#A40D38","align":"left"}),
                    ("export_artboard",export_args(b)),
                ]
                if refreshed:
                    plan.append(("export_artboard",export_args(a)))
                selected.clear()
                selected.update({"case":case,"count":0,"plan":plan,"frame":a,"capture":fetch})
                terminal,message,returned_chat = await terminal_from_composer(page,case_prompt,terminals)
                chat_id = chat_id or returned_chat
                assert returned_chat == chat_id
                assert selected["count"] == len(plan)+1
                blocks = message["blocks"]
                persisted_reply = await page.request.get(urljoin(local_app, f"/api/comfyart/bot/chats/{chat_id}"))
                assert persisted_reply.ok
                persisted = next(row for row in (await persisted_reply.json())["messages"] if row["id"] == message["id"])
                assert persisted["status"] == message["status"] and persisted["blocks"] == blocks
                observed_uses = [block for block in blocks if block.get("type") == "tool_use"]
                assert [block["name"] for block in observed_uses] == [name for name,args in plan]
                assert [block["input"] for block in observed_uses] == [args for name,args in plan]
                exports = [json.loads(block["text"]) for block in blocks if block.get("name") == "export_artboard"
                           and block.get("type") == "tool_result" and block.get("status") == "success"]
                edits = [json.loads(block["text"]) for block in blocks if block.get("name") == "add_text"
                         and block.get("type") == "tool_result" and block.get("status") == "success"]
                edit, = edits
                assert [result["id"] for result in exports] == ([a,b,a] if refreshed else [a,b])
                assert all(result["status"] == "done" and result["format"] == "png"
                           and (result["width"],result["height"]) == CANVAS for result in exports)
                assert all(re.fullmatch(r"[0-9a-f]{64}", result["content_revision"]) for result in exports)
                assert exports[0] == selected["initial_receipt"]
                old_a = selected["initial_image"]
                assert digest(old_a) == exports[0]["sha256"]
                assert (archive/"A.png").read_bytes() == old_a
                unchanged_b = await fetch(exports[1]["url"])
                assert digest(unchanged_b) == exports[1]["sha256"]
                assert (archive/"B.png").read_bytes() == unchanged_b
                b_revision = b_revision or exports[1]["content_revision"]
                assert b_revision == exports[1]["content_revision"]

                edited_scene = await page.evaluate(authored,edited_id)
                edited_baseline = base_c if outside else base_a
                inserted, = [shape for shape in edited_scene if shape["id"] == edit["id"]]
                assert inserted["type"] == "ca-text" and inserted["parentId"] == edited_id
                assert inserted["props"]["text"] == LABEL
                assert [shape for shape in edited_scene if shape["id"] != edit["id"]] == edited_baseline
                assert await page.evaluate(original_records,original_ids) == original_layers
                assert await page.evaluate(authored,b) == base_b
                if outside:
                    assert await page.evaluate(authored,a) == base_a
                else:
                    assert await page.evaluate(authored,c) == base_c

                row = page.locator(".ca-chat__bot").nth(row_index)
                await row.scroll_into_view_if_needed()
                should_finish = STAGE == "baseline" or refreshed or outside
                if should_finish:
                    await expect(row.get_by_text(CLAIM,exact=True)).to_be_visible()
                else:
                    await expect(row.locator('.ca-run[data-key="stuck:self_check_failed"]')).to_be_visible()
                visible_copy = await row.inner_text()
                emitted = CLAIM in "".join(streamed.get(case,[]))
                persisted_claim = CLAIM in [block.get("text") for block in blocks if block.get("type") == "text"]
                assert (CLAIM in visible_copy) == persisted_claim == emitted == should_finish
                terminal.get("run",{}).pop("run_id",None)
                check = terminal["self_check"]
                assert check["expected"] == 2 and check["generated"] == 0
                if should_finish:
                    assert terminal["status"] == "done" and check["self_check"] == "pass"
                    assert check["exported_artboards"] == check["placed"] == 2 and check["missing"] == 0
                    assert set(check["placed_ids"]) == {a,b}
                    assert not check.get("stale_export_ids")
                else:
                    assert terminal["status"] == "error" and check["self_check"] == "fail"
                    assert check["exported_artboards"] == 2
                    assert check["placed"] == check["missing"] == 1
                    assert check["placed_ids"] == [b]
                    assert check["stale_export_ids"] == [a]
                    assert terminal["run"]["stop"]["code"] == "stuck:self_check_failed"
                    assert "请重新导出已修改的画板。" in visible_copy

                await page.evaluate("""ids => {
                    const ed=window.__caEditor;
                    ed.select(...ids);
                    ed.zoomToSelection({animation:{duration:0}});
                    ed.selectNone();
                }""",bounds_to_capture)
                await page.screenshot(path=OUT/f"{case}-terminal.jpg",type="jpeg",quality=88)
                if refreshed:
                    current_result = exports[2]
                else:
                    # This independent export follows turn_done and is never input to delivery.
                    current_result = await local_tool("export_artboard",export_args(edited_id))
                current_png = await fetch(current_result["url"])
                prior_png = (archive/"C.png").read_bytes() if outside else old_a
                assert digest(current_png) == current_result["sha256"] != digest(prior_png)
                first_a_kept = None
                distinct_a_urls = None
                if not outside:
                    assert current_result["content_revision"] != exports[0]["content_revision"]
                    distinct_a_urls = current_result["url"] != exports[0]["url"]
                    assert distinct_a_urls
                    assert await fetch(exports[0]["url"]) == old_a
                    first_a_kept = True
                diff = ImageChops.difference(bitmaps(prior_png),bitmaps(current_png)).getbbox()
                assert diff
                assert LABEL_BOX[0] <= diff[0] < diff[2] <= LABEL_BOX[2]
                assert LABEL_BOX[1] <= diff[1] < diff[3] <= LABEL_BOX[3]
                if refreshed:
                    assert rendered_after_stale == current_png
                    assert (OUT.parent/"candidate-01"/"refreshed-A-1x.png").read_bytes() == current_png
                elif not outside:
                    rendered_after_stale = current_png
                before = bitmaps(prior_png,LABEL_BOX)
                after = bitmaps(current_png,LABEL_BOX)
                comparison = Image.new("RGB",(1450,420),"#eadfe6")
                comparison.paste(before,(0,0))
                comparison.paste(after,(0,210))
                comparison.thumbnail((1015,294),Image.Resampling.LANCZOS)
                comparison.save(OUT/f"{case}-real-png-patch.jpg",quality=94,optimize=True)
                receipts[case] = {"terminal":terminal,"tool_order":[name for name,args in plan],
                                  "literal_prompt":case_prompt,"initial_a_receipt":exports[0],
                                  "unchanged_b_receipt":exports[1],"edited_artboard":edited_id,
                                  "current_edited_artboard_receipt":current_result,
                                  "current_receipt_in_agent_turn":refreshed,
                                  "distinct_a_export_urls":distinct_a_urls,
                                  "historical_a_url_remains_byte_identical_if_distinct":first_a_kept,
                                  "same_edited_a_png_across_cases":True if refreshed else None,
                                  "edited_pixel_bounds":diff,"original_a_and_b_match_archived":True,
                                  "only_child_added_to_edited_artboard":inserted["props"]["text"],
                                  "full_claim_streamed":emitted,"full_claim_in_persisted_message":persisted_claim,
                                  "full_claim_visible":CLAIM in visible_copy,"terminal_blocks_persisted":True}
                shared.save("receipt.json",{"pins":exact_gate,"stage":STAGE,"literal_prompt":prompt,
                                            "frames":assigned,"actual_paid_source_batch":"1100-yebai-paid-b0d10906/live",
                                            "cases":receipts,"other_frames_and_source_children_unchanged":True,
                                            "original_layer_and_asset_records_unchanged":True,
                                            "total_provider_cost_usd":0,"media_supplier_quotes_uploads_submits":[0,0,0],
                                            "loopback_model_requests":events})
                if not outside:
                    erased = await local_tool("delete_shapes",{"ids":[edit["id"]]})
                    assert erased["deleted"] == [edit["id"]]
                    assert await page.evaluate(authored,a) == base_a
            assert len(events) == 13
            assert {read["case"] for read in targeted_reads} == set(CASES)
            for read in targeted_reads:
                value=read["response"]
                assert set(value) == {"shapes","export_revisions"}
                assert set(read["requested"]) == {a,b}
                assert set(value["export_revisions"]) == {a,b}
                assert {row["id"] for row in value["shapes"]} == {a,b}
                assert all(set(row) == {"id","type","width","height"} for row in value["shapes"])
                assert read["text_chars"] < 4000 < global_text_chars
            shared.save("compact-verification.json",{"ordinary_canvas_shapes":global_shape_count,
                        "ordinary_canvas_text_chars":global_text_chars,
                        "verification_calls":targeted_reads})
            assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"])

        finally:
            await browser.close()
