"""$0 Composer replay of native-export wording on exact e5e048f5."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from subprocess import check_output
from urllib.parse import urljoin
from zipfile import ZipFile

from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image
from playwright.async_api import async_playwright, expect
import pytest

from ComfyArt.api import bot_turns
import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_a_class_fullapp_e2e_911 import _calls, _reply
from test_e2e_create_entry_650 import _listing

HERE = Path(__file__).parent
OUT = Path(os.environ["PACKAGING_QA_OUT"])
PIN = "e5e048f5a00d1706808d911a8cd6ef5919e13156"
TREE = "3bf6f963ab18d139c43a1a24c3002b0aa46af0f7"
DIST = "7351364bed6c46eb7be4e45ab30eed365c72a7c1"
A = "shape:cDZ_eZDBMwXQmVrDo2aM4"
OTHER = "shape:unrelated-test"
SIZE = (1280, 720)
AFTER = "0f494006aeddb52594fb6ee3517d4da76ce84491d6bec1af626104500ba2daf6"
SOURCE_SHA = "9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5"
SCENE_SHA = "daf15e911e4ca89c1691044e6e8122c0ed43e99e5ce7bfa3de5cde9b9a6b1dd8"
SLUG = "editable-photo-shadow-finishing"
TITLE = "Editable Photo Shadow Finishing"
CLAIM = "已导出完成的画板 1× PNG。"


def digest(data):
    return sha256(data).hexdigest()


@pytest.fixture
async def planner(local_app):
    current, events = {}, []
    app = web.Application()

    async def complete(request):
        body = await request.json()
        assert request.url.host in {"127.0.0.1", "localhost"}
        assert body["model"] == "qa-named-native-exports"
        image_in_request = "data:image" in json.dumps(body["messages"])
        index = current["count"]
        current["count"] += 1
        plan = current["plan"]
        assert index <= len(plan) + 3, "Unexpected extra language request"
        tool = plan[index] if index < len(plan) else None
        events.append({
            "case": current["case"],
            "ordinal": index + 1,
            "tool": tool[0] if tool else None,
            "model": "scripted-loopback",
            "image_in_request": image_in_request,
        })
        if tool:
            outgoing = _calls(tool)
            outgoing["choices"][0]["message"]["tool_calls"][0]["id"] = f"qa-{current['case']}-{index + 1}"
        else:
            outgoing = _reply(current["claim"])
        return web.json_response(outgoing)

    async def models(request):
        return web.json_response({"data": [{"id": "qa-named-native-exports", "context_length": 65536}]})

    app.router.add_post("/chat/completions", complete)
    app.router.add_get("/models", models)
    server = TestServer(app)
    await server.start_server()
    shared.write_settings(**{
        "enable-bot": True, "enable-mcp": True, "bot-provider": "local-llm", "llm_mode": "custom",
        "llm_provider": "local", "bot-local-llm-url": str(server.make_url("")).rstrip("/"),
        "bot-model-local-llm": "qa-named-native-exports", "memory-enabled": False,
        "proactive-memory": False, "proactive-skills": False, "proactive-review": False,
    })
    try:
        yield current, events
    finally:
        await server.close()


async def submit(page, prompt, terminals):
    before = len(terminals)
    await page.locator(".ca-composer__input").fill(prompt)
    async with page.expect_response(
        lambda res: res.request.method == "POST" and res.url.endswith("/send")
    ) as pending:
        await page.locator('button.ca-composer__slot[data-slot="send"]').click()
    response = await pending.value
    assert response.ok
    request = response.request.post_data_json
    assert request["text"] == prompt and not request.get("attachments")
    chat = response.url.split("/")[-2]
    terminal = await shared._wait(lambda: terminals[-1] if len(terminals) > before else None, timeout=90)
    assert terminal, "Composer turn did not finish"
    messages = shared.chat_store.list_messages(chat)
    assistant = [m for m in messages if m["role"] == "assistant"][-1]
    assert assistant["status"] == terminal["status"]
    return response.status, terminal, assistant


async def import_skill(page):
    package = Path(os.environ["SONA_SKILL_ZIP"]).read_bytes()
    with ZipFile(BytesIO(package)) as archive:
        assert any(name.endswith("SKILL.md") for name in archive.namelist())
    await page.get_by_test_id("rail-skills").click()
    await page.get_by_test_id("skills-create-menu").click()
    await page.get_by_test_id("skills-import").click()
    await page.get_by_test_id("skill-import-zip-input").set_input_files({
        "name": f"{SLUG}.zip", "mimeType": "application/zip", "buffer": package,
    })
    await page.get_by_test_id("skill-import-dialog").wait_for(state="detached")
    await page.keyboard.press("Escape")
    owned = page.get_by_test_id("skills-group-yours")
    await owned.locator(f'[data-testid="skills-wall-card"][data-skill="{SLUG}"]').get_by_role(
        "heading", name=TITLE).click()
    await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(TITLE)
    return digest(package)


@pytest.mark.asyncio
async def test_native_export_wording_composer(local_app, mock_ws, ws_forward, planner, monkeypatch):
    selected, events = planner
    terminals = []
    forward = bot_turns.broadcast

    def observed(name, payload):
        if name == "turn_done":
            run = payload.get("run") or {}
            terminals.append({
                "status": payload.get("status"),
                "error": payload.get("error"),
                "self_check": payload.get("self_check"),
                "stop": (run.get("stop") or {}),
            })
        return forward(name, payload)

    monkeypatch.setattr(bot_turns, "broadcast", observed)
    monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
    pins = check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins == [PIN, TREE, DIST]
    assert not check_output(["git", "--no-optional-locks", "status", "--porcelain"], text=True).strip()

    record = json.loads(Path(os.environ["SONA_RECORDED"]).read_text(encoding="utf-8"))
    prompt = record["exact_prompt"]
    assert record["frame"] == A
    paid = Path(os.environ["SONA_SOURCE_PHOTO"]).read_bytes()
    assert digest(paid) == SOURCE_SHA
    proof = json.loads(Path(os.environ["SONA_SCENE_PROOF"]).read_text())
    assert proof["png_sha256"] == SCENE_SHA
    original = proof["frame_and_children"]
    raster, = [id_ for id_, item in original.items() if item["type"] == "image"]
    archived_after = Path(os.environ["SONA_ARCHIVED_PNG"]).read_bytes()
    assert digest(archived_after) == AFTER
    steps = json.loads((HERE / "shadow-actions.json").read_text())

    cases = {}
    receipt = {
        "pins": dict(zip(("head", "tree", "dist"), pins)),
        "recorded_live_pins": record["recorded_live_pins"],
        "recorded_png": AFTER,
        "scope": "Local loopback planner drives the real Composer, MCP, canvas and native export on exact e5e048f5. No supplier call.",
        "cases": cases,
    }

    def save():
        receipt["loopback_model_requests"] = events
        receipt["media_supplier_quotes_uploads_submits"] = [
            len(mock_ws["quotes"]), len(mock_ws["uploads"]), len(mock_ws["submits"])
        ]
        assert receipt["media_supplier_quotes_uploads_submits"] == [0, 0, 0]
        receipt["new_supplier_cost_usd"] = 0
        shared.save("receipt.json", receipt)

    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path="/usr/bin/google-chrome")
        try:
            context = await browser.new_context(
                viewport={"width": 1500, "height": 950}, locale="zh-CN",
                service_workers="block", accept_downloads=True,
            )
            await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
            await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: ws_forward.append(ws))
            page = await context.new_page()
            await page.add_init_script(
                "localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')"
            )
            await page.route("**/api/userdata?dir=*", _listing)
            await page.goto(local_app)
            skill_sha = await import_skill(page)
            receipt["skill_zip_sha256"] = skill_sha
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
            project, _ = await shared._bind_open_project(page)
            endpoint = urljoin(page.url, f"/api/comfyart/mcp?project={project}")

            async def tool(name, args):
                response = await page.request.post(endpoint, data={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": name, "arguments": args},
                }, timeout=45000)
                body = await response.json()
                assert response.ok and "error" not in body and not body["result"].get("isError"), body
                return json.loads(body["result"]["content"][0]["text"])

            async def fetch(relative):
                response = await page.request.get(urljoin(local_app, relative), max_redirects=0)
                assert response.ok
                return await response.body()

            known = await page.evaluate(
                "() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'image').map(s => s.id)"
            )
            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files({
                "name": "supplier-anchor.png", "mimeType": "image/png", "buffer": paid,
            })
            source = await (await page.wait_for_function(r"""known => {
                const ed = window.__caEditor;
                const s = ed.getCurrentPageShapes().find(s => s.type === 'image' && !known.includes(s.id)
                    && /\/view[?]/.test(ed.getAsset(s.props.assetId)?.props.src || ''));
                return s && {id: s.id, asset: s.props.assetId, src: ed.getAsset(s.props.assetId).props.src};
            }""", arg=known)).json_value()
            assert await fetch(source["src"]) == paid
            await page.evaluate("""({original, frame, photo, source}) => {
                const ed = window.__caEditor;
                original[frame].parentId = ed.getCurrentPageId();
                delete original[frame].meta.exported;
                original[photo].props.assetId = source.asset;
                ed.updateShape({id: source.id, type: 'image', x: -1600, y: -4700});
                ed.store.put(Object.values(original));
            }""", {"original": original, "frame": A, "photo": raster, "source": source})
            await page.evaluate("""id => {
                const ed = window.__caEditor;
                ed.createShape({id, type: 'frame', parentId: ed.getCurrentPageId(), x: 3400, y: -402, props: {name: 'QA unrelated', w: 1280, h: 720}});
            }""", OTHER)
            await page.evaluate("""id => {
                const ed = window.__caEditor;
                ed.createShape({type: 'geo', parentId: id, x: 40, y: 40, props: {geo: 'rectangle', w: 240, h: 160, fill: 'solid', color: 'grey'}});
            }""", OTHER)
            await page.evaluate("() => document.fonts.ready")
            snapshot = await page.evaluate("""frame => {
                const ed = window.__caEditor;
                const ids = [...ed.getShapeAndDescendantIds([frame])];
                return {
                  page: ed.getCurrentPageId(),
                  count: ids.length,
                  shapes: ids.map(id => {
                    const s = ed.getShape(id);
                    const asset = s.props && s.props.assetId ? ed.getAsset(s.props.assetId) : null;
                    return {id, type: s.type, parentId: s.parentId, x: s.x, y: s.y,
                            w: s.props && s.props.w, h: s.props && s.props.h,
                            assetId: s.props && s.props.assetId,
                            src: asset && asset.props && asset.props.src};
                  }),
                  pageShapes: ed.getCurrentPageShapes().map(s => ({id:s.id, type:s.type, parentId:s.parentId, x:s.x, y:s.y}))
                };
            }""", A)
            (OUT / "scene-after-restore.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2))
            await page.screenshot(path=OUT / "scene-after-restore.jpg", type="jpeg", quality=80)

            async def capture(name, focus):
                await page.evaluate("""async id => {
                    const ed = window.__caEditor;
                    ed.select(id);
                    ed.zoomToSelection({animation: {duration: 0}});
                    ed.selectNone();
                    await document.fonts.ready;
                    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                }""", focus)
                rows = page.locator(".ca-chat__bot")
                if await rows.count():
                    await rows.nth((await rows.count()) - 1).scroll_into_view_if_needed()
                try:
                    await page.wait_for_function("""id => {
                        const image = document.querySelector(`.tl-shape[data-shape-id=${JSON.stringify(id)}] img.tl-image`);
                        return image?.complete && image.naturalWidth > 0;
                    }""", arg=raster, timeout=8000)
                except Exception:
                    pass
                await page.screenshot(path=OUT / name, type="jpeg", quality=86)

            async def run_case(key, text, plan, claim, focus):
                selected.update(case=key, count=0, plan=plan, claim=claim)
                http, terminal, message = await submit(page, text, terminals)
                blocks = message["blocks"]
                used = [(b.get("name"), b.get("input")) for b in blocks if b.get("type") == "tool_use"]
                exports = []
                for block in blocks:
                    if block.get("type") == "tool_result" and block.get("name") == "export_artboard" and block.get("status") == "success":
                        result = json.loads(block["text"])
                        data = await fetch(result["url"])
                        assert digest(data) == result["sha256"]
                        with Image.open(BytesIO(data)) as png:
                            assert png.format == "PNG"
                            size = png.size
                        exports.append({
                            "id": result["id"], "sha256": result["sha256"],
                            "width": result["width"], "height": result["height"],
                            "format": result["format"], "status": result["status"],
                            "decoded_size": list(size),
                            "matches_recorded_sona_png": result["sha256"] == AFTER,
                            "matches_local_completed_sona_png": result["sha256"] == "ccb1a1d4c5b33643ae01d551a1fda1cb361d52b95f0146a2bfdff77b88ce74f8",
                        })
                        (OUT / f"{key}-export.png").write_bytes(data)
                await capture(f"{key}-terminal.jpg", focus)
                visible = ""
                rows = page.locator(".ca-chat__bot")
                if await rows.count():
                    visible = await rows.nth((await rows.count()) - 1).inner_text()
                cases[key] = {
                    "prompt": text,
                    "composer_http": http,
                    "tool_order": [name for name, _ in used],
                    "exports": exports,
                    "terminal": terminal,
                    "assistant_text": [b.get("text") for b in blocks if b.get("type") in ("text", "notice")],
                    "visible_reply": visible,
                    "planner_calls": selected["count"],
                }
                save()
                return terminal, exports, used

            sona_plan = [
                ("skill", {"action": "read", "id": SLUG}),
                ("get_canvas", {}),
                ("add_gradient_shape", steps[0]["arguments"]),
                ("add_shape", steps[1]["arguments"]),
                ("export_artboard", {"id": A, "width": 1280, "height": 720}),
            ]
            terminal, exports, used = await run_case("saved-sona-prompt", prompt, sona_plan, CLAIM, A)
            check = terminal["self_check"] or {}
            assert terminal["status"] == "done", terminal
            assert check.get("self_check") == "pass", check
            assert check.get("exported_artboards") == check.get("placed") == 1
            assert check.get("generated") == check.get("missing") == 0
            assert check.get("placed_ids") == [A]
            assert exports and exports[-1]["matches_recorded_sona_png"]
            assert [name for name, _ in used if name != "get_canvas"][:4] == [
                "skill", "add_gradient_shape", "add_shape", "export_artboard"
            ] or [name for name, _ in used].count("export_artboard") == 1

            wording = "请导出完成的画板为 PNG。"
            terminal, exports, used = await run_case(
                "completed-artboard-wording", wording,
                [("export_artboard", {"id": A, "width": 1280, "height": 720})],
                CLAIM, A,
            )
            check = terminal["self_check"] or {}
            assert terminal["status"] == "done", terminal
            assert check.get("self_check") == "pass", check
            assert check.get("placed_ids") == [A]
            assert check.get("generated") == 0 and check.get("missing") == 0
            assert exports and exports[-1]["id"] == A and exports[-1]["matches_recorded_sona_png"]

            ack = "禁止生成媒体。导出成功后用一句话汇报。"
            terminal, exports, used = await run_case(
                "acknowledgement-alone", ack, [], "收到。", A,
            )
            check = terminal["self_check"] or {}
            assert not exports
            assert check.get("self_check") == "skip" or not check.get("exported_artboards")

            other_prompt = (
                f"引用 {A}。使用 export_artboard 导出画板 {OTHER} 的 1× PNG。禁止生成媒体。"
            )
            terminal, exports, used = await run_case(
                "another-named-frame", other_prompt,
                [("export_artboard", {"id": A, "width": 1280, "height": 720})],
                "已导出。", OTHER,
            )
            check = terminal["self_check"] or {}
            assert terminal["status"] != "done", terminal
            assert check.get("self_check") == "fail", check
            assert check.get("placed") == 0 and check.get("missing") == 1

            gen_prompt = prompt + "另外请生成一张新图。"
            terminal, exports, used = await run_case(
                "positive-generation-clause", gen_prompt,
                [("export_artboard", {"id": A, "width": 1280, "height": 720})],
                CLAIM, A,
            )
            check = terminal["self_check"] or {}
            assert check.get("self_check") == "fail", check
            assert terminal["status"] != "done", terminal
            assert check.get("generated") == 0

            save()
        finally:
            await browser.close()
