"""Named two-artboard export regression using archived real boards and native Chromium compositor."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from subprocess import check_output
import sys
import types
from urllib.parse import urljoin
from uuid import NAMESPACE_URL, uuid5

from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image, ImageChops
from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_a_class_fullapp_e2e_911 import _calls, _reply
from test_e2e_create_entry_650 import _listing
from ComfyArt.api import bot_turns
from ComfyArt.bot import agent_loop

OUT = Path(os.environ["PACKAGING_QA_OUT"])
SOURCES = Path(os.environ["NAMED_EXPORT_SOURCE"])
PIN = os.environ["NAMED_EXPORT_PIN"]
STAGE = os.environ["NAMED_EXPORT_STAGE"]
BASE = "c623efe5259d14b3224b5fe42a200aea316cf9fb"
CLAIM = "Both requested artboards were exported as 1× PNGs."
CASES = (("wrong-ac","AC"), ("missing-all",""), ("correct-ab","AB"))
DIST = "7351364bed6c46eb7be4e45ab30eed365c72a7c1"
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
def exact_gate(monkeypatch):
    """Freeze only the edited production module when running the old branch on the shared checkout."""
    head, tree, dist = check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"], text=True).splitlines()
    assert dist == DIST
    worktree = check_output(["git","--no-optional-locks","status","--porcelain"], text=True).splitlines()
    disk_source = Path("bot/agent_loop.py").read_bytes()
    if STAGE == "baseline":
        assert PIN == BASE
        changed = check_output(["git","diff","--name-only",BASE,head], text=True).splitlines()
        edited = [entry[3:] for entry in worktree]
        assert all(path == "bot/agent_loop.py" or path.startswith("tests/") for path in changed + edited)
        tree = check_output(["git","rev-parse",f"{BASE}^{{tree}}"], text=True).strip()
        exact_source = check_output(["git","show",f"{BASE}:bot/agent_loop.py"])
        if disk_source != exact_source:
            from ComfyArt import bot
            module = types.ModuleType("ComfyArt.bot.agent_loop")
            module.__package__ = "ComfyArt.bot"
            module.__file__ = f"<{BASE}:bot/agent_loop.py>"
            monkeypatch.setitem(sys.modules,module.__name__,module)
            monkeypatch.setattr(bot,"agent_loop",module)
            exec(compile(exact_source,module.__file__,"exec"),module.__dict__)
    else:
        assert STAGE == "candidate" and not worktree and head == PIN and PIN != BASE
        exact_source = disk_source
        assert check_output(["git","show",f"{PIN}:bot/agent_loop.py"]) == exact_source
    return {"head":PIN,"tree":tree,"dist":dist,"shared_checkout_head":head,
            "agent_loop_source_sha256":digest(exact_source),
            "baseline_module_frozen_from_git":STAGE == "baseline" and disk_source != exact_source}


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
        assert count <= 1, "An export result should finish without generation or another planner turn"
        events.append({"case":selected["case"], "ordinal":count + 1,
                       "model":"scripted-loopback", "tools": list(selected["labels"]) if count == 0 else []})
        if count == 0 and selected["labels"]:
            return web.json_response(_calls(*[
                ("export_artboard", {"id":key, "width":CANVAS[0], "height":CANVAS[1]})
                for key in selected["ids"]
            ]))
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
async def test_named_export_terminal_copy(local_app, mock_ws, ws_forward, planner, exact_gate, monkeypatch):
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

    monkeypatch.setattr(bot_turns, "broadcast", observed_broadcast)
    monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda:dict(shared.mcp_commands._pages))
    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")
        try:
            context = await browser.new_context(viewport={"width":1560,"height":960}, locale="en-US",
                                                service_workers="block", accept_downloads=True)
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda r:r.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws:ws_forward.append(ws))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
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
            prompt = (f"Keep reference artboard {assigned['C']}. Export two artboards "
                      f"{assigned['A']} and artboard {assigned['B']} as 2560×1440 1× PNGs. "
                      "Do not generate media.")
            receipts = {}
            all_hashes = {}
            png_originals = Path(os.environ["NAMED_EXPORT_PRIOR_PNG"])
            assert png_originals.is_dir()
            reference_scene = """id => {
                const ed = window.__caEditor
                return [ed.getShape(id), ...ed.getCurrentPageShapes().filter(s=>s.parentId===id)]
                    .map(({id,type,parentId,x,y,rotation,opacity,props}) => (
                        {id,type,parentId,x,y,rotation,opacity,props}));
            }"""
            reference_before = await page.evaluate(reference_scene, assigned["C"])

            saved_messages = {}
            chat_id = None
            for row_index, (case, labels) in enumerate(CASES):
                chosen_ids = [assigned[label] for label in labels]
                selected.update({"case":case,"count":0,"labels":labels,"ids":chosen_ids})
                terminal, message, returned_chat = await terminal_from_composer(page,prompt,terminals)
                chat_id = chat_id or returned_chat
                assert returned_chat == chat_id
                blocks = message["blocks"]
                saved_messages[case] = message
                exports = [json.loads(block["text"]) for block in blocks if block.get("name") == "export_artboard"
                           and block.get("type") == "tool_result" and block.get("status") == "success"]
                assert [result["id"] for result in exports] == chosen_ids
                bitmaps = []
                for label, result in zip(labels,exports,strict=True):
                    assert result["format"] == "png" and (result["width"],result["height"]) == CANVAS
                    assert result["status"] == "done"
                    downloaded = await page.request.get(urljoin(local_app,result["url"]), max_redirects=0)
                    assert downloaded.ok
                    data = await downloaded.body()
                    assert digest(data) == result["sha256"]
                    with Image.open(BytesIO(data)) as rendered, Image.open(BytesIO(archived_source(label)[1])) as source:
                        assert rendered.size == CANVAS and rendered.format == "PNG"
                        difference = ImageChops.difference(rendered.convert("RGB"), source.convert("RGB")).getbbox()
                    assert difference is None, (label, difference)
                    bitmaps.append({"label":label,"frame_id":result["id"],"dimensions":CANVAS,
                                    "png_sha256":result["sha256"],"source_sha256":ASSETS[label][1],
                                    "source_rgb_difference_bounds":difference})
                    existing = png_originals / f"{label}.png"
                    assert existing.read_bytes() == data, f"Archived {label} differs from this native export"
                    assert all_hashes.setdefault(label, result["sha256"]) == result["sha256"]
                    bitmaps[-1]["byte_identical_to_archived_8742_png"] = True
                    bitmaps[-1]["bytes"] = len(data)
                persisted_reply = await page.request.get(urljoin(local_app, f"/api/comfyart/bot/chats/{chat_id}"))
                assert persisted_reply.ok
                persisted = next(row for row in (await persisted_reply.json())["messages"] if row["id"] == message["id"])
                assert persisted["status"] == message["status"] and persisted["blocks"] == blocks
                row = page.locator(".ca-chat__bot").nth(row_index)
                await row.scroll_into_view_if_needed()
                check = terminal["self_check"]
                if case == "correct-ab":
                    await expect(row.get_by_text(CLAIM,exact=True)).to_be_visible()
                else:
                    await expect(row.locator('.ca-run[data-key="stuck:self_check_failed"]')).to_be_visible()
                visible_copy = await row.inner_text()
                assistant_text = [block.get("text") for block in blocks if block.get("type") == "text"]
                was_streamed = CLAIM in "".join(streamed.get(case, []))
                assert (CLAIM in visible_copy) == (CLAIM in assistant_text)
                should_claim = STAGE == "baseline" or case == "correct-ab"
                assert (CLAIM in assistant_text) == should_claim
                assert was_streamed == should_claim
                await page.screenshot(path=OUT/f"{case}-terminal.jpg", type="jpeg", quality=86)
                terminal.get("run", {}).pop("run_id",None)
                receipts[case] = {"actually_exported":labels,"native_bitmaps":bitmaps,"terminal":terminal,
                                  "planner_calls":selected["count"],"last_assistant_text":
                                  [block.get("text") for block in blocks if block.get("type") in ("text","notice")],
                                  "full_claim_streamed":was_streamed,"full_claim_visible":CLAIM in visible_copy,
                                  "terminal_blocks_persisted":True}
                assert await page.evaluate(reference_scene, assigned["C"]) == reference_before
                shared.save("receipt.json",{"pins":exact_gate,"stage":STAGE,"literal_prompt":prompt,"frames":assigned,
                                            "actual_paid_source_batch":"1100-yebai-paid-b0d10906/live",
                                            "native_artboard_count":len(assigned),"cases":receipts,
                                            "reference_frame_and_child_unchanged":True,
                                            "total_provider_cost_usd":0,"media_supplier_quotes_uploads_submits":[0,0,0],
                                            "loopback_model_requests":events})
                assert selected["count"] == (2 if labels else 1)
                assert check["expected"] == 2 and check["generated"] == 0
                if case == "correct-ab":
                    assert terminal["status"] == "done" and check["self_check"] == "pass"
                    assert check["exported_artboards"] == check["placed"] == 2 and check["missing"] == 0
                    assert set(check["placed_ids"]) == set(chosen_ids)
                else:
                    assert terminal["status"] == "error" and check["self_check"] == "fail"
                    verified = 1 if labels else 0
                    assert check["exported_artboards"] == check["placed"] == verified
                    assert check["missing"] == 2 - verified
                    assert check["placed_ids"] == ([assigned["A"]] if verified else [])
                    assert terminal["run"]["stop"]["code"] == "stuck:self_check_failed"
            assert len(set(all_hashes.values())) == 3
            assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"])

            # A full new Chromium process opens the saved project, then the native History UI
            # fetches the persisted chat. This excludes a tab reload with cached message atoms.
            assert chat_id
            await browser.close()
            ws_forward.clear()
            shared.mcp_commands._pages.clear()
            browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")
            reopened = await browser.new_context(viewport={"width":1560,"height":960}, locale="en-US",
                                                 service_workers="block")
            await reopened.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda r:r.abort())
            await reopened.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws:ws_forward.append(ws))
            cold_page = await reopened.new_page()
            await cold_page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
            await cold_page.route("**/api/userdata?dir=*", _listing)
            await cold_page.goto(f"{local_app}?project={project}")
            await cold_page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))",
                                              arg=list(assigned.values()), timeout=20000)
            await cold_page.locator(".lm-loader").wait_for(state="detached", timeout=12000)
            await cold_page.get_by_title("Chat History", exact=True).click()
            menu = cold_page.locator(".ca-history__item")
            await expect(menu).to_have_count(1)
            async with cold_page.expect_response(lambda response:
                response.request.method == "GET" and response.url.endswith(f"/comfyart/bot/chats/{chat_id}")
            ) as fetched_chat:
                await menu.click()
            reply = await fetched_chat.value
            assert reply.ok
            reloaded = {m["id"]:m for m in (await reply.json())["messages"] if m["role"] == "assistant"}
            rows = cold_page.locator(".ca-chat__bot")
            await expect(rows).to_have_count(len(CASES))
            cold_proof = {}
            for row_index,(case,labels) in enumerate(CASES):
                saved = saved_messages[case]
                stored = reloaded[saved["id"]]
                assert saved["status"] == stored["status"] and saved["blocks"] == stored["blocks"]
                row = rows.nth(row_index)
                await row.scroll_into_view_if_needed()
                if case != "correct-ab":
                    await expect(row.locator('.ca-run[data-key="stuck:self_check_failed"]')).to_be_visible()
                expected_claim = STAGE == "baseline" or case == "correct-ab"
                assert (CLAIM in await row.inner_text()) == expected_claim
                cold_files = []
                for block in stored["blocks"]:
                    if block.get("name") != "export_artboard" or block.get("type") != "tool_result" or block.get("status") != "success":
                        continue
                    output = json.loads(block["text"])
                    label, = [name for name,frame in assigned.items() if frame == output["id"]]
                    image = await cold_page.request.get(urljoin(local_app,output["url"]), max_redirects=0)
                    assert image.ok
                    data = await image.body()
                    assert digest(data) == output["sha256"] == all_hashes[label]
                    assert data == (png_originals/f"{label}.png").read_bytes()
                    cold_files.append({"label":label,"sha256":output["sha256"]})
                assert [item["label"] for item in cold_files] == list(labels)
                cold_proof[case] = {"stored_blocks_equal":True, "full_claim_visible":expected_claim,
                                    "verified_artboard_ids":receipts[case]["terminal"]["self_check"]["placed_ids"],
                                    "reopened_native_tool_receipts":cold_files}
                if case in {"wrong-ac","missing-all","correct-ab"}:
                    await cold_page.screenshot(path=OUT/f"{case}-cold.jpg", type="jpeg", quality=86)
            shared.save("cold-receipt.json", {"new_chromium_process":True,
                "history_reloaded_persisted_messages":True,"scope":"same real native artboards and exported bytes",
                "cases":cold_proof,"planner_requests_added_by_reopen":0})
            assert len(events) == sum(2 if labels else 1 for _,labels in CASES)

        finally:
            await browser.close()
