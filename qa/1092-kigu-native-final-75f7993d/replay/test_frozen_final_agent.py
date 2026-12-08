"""Replay the frozen KIGU Final through the real native Agent and public MCP."""

import hashlib
import io
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest
from PIL import Image
from playwright.async_api import async_playwright

from ComfyArt.api import bot_turns, chat_store, providers
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from frozen_brief import BRIEF, LABELS, SKILL
from server import PromptServer
from test_a_class_fullapp_e2e_911 import (
    _attached, _bind_open_project, _calls, _cancel_asks, _last_tool_json, _reply, _wait, local_agent, ws_forward,
)
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_product_packaging_quote_e2e_959 import _send_text

ROOT = Path(__file__).resolve().parent
OUT = Path(os.environ["CA_COMPARE_OUT"])
EXPECT = os.environ["CA_COMPARE_EXPECT_END"]
SOURCES = [
    ("approved-after.jpg", Path(os.environ["CA_COMPARE_AFTER"]),
     "b112ca2bd5587056cf6d1a1552e58f5fee4c3078c2f97a862f3f46ac7b1e9782"),
    ("approved-before.jpg", Path(os.environ["CA_COMPARE_BEFORE"]),
     "d6d95d2f667c8e273212aeb65dbe2cc69a3c7934685a07171d84715b72bf059b"),
]
CROP = {"left": 0.015555555555555564, "top": 0, "right": 0.9044444444444444, "bottom": 1}
MARK = "左右等分静态对比"
RESULT = "已交付一张 2048×1152 静态前后对比图。画板文字可编辑，两张已验收原件仍保留。"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def planner(state):
    calls = []
    state["fixture_calls"] = calls

    def issue(*items):
        first = len(calls)
        calls.extend({"tool": name, "arguments": arguments} for name, arguments in items)
        reply = _calls(*items)
        for offset, item in enumerate(reply["choices"][0]["message"]["tool_calls"]):
            item["id"] = f"kigu-native-final-{first + offset}"
        return reply

    def respond(messages, index):
        if index == 0:
            attached = _attached(messages)
            assert [item["id"] for item in attached] == state["source_ids"]
            return issue(("skill", {"action": "read", "id": SKILL, "limit": 2500}))
        if "skill_last_index" not in state:
            page = _last_tool_json(messages, "content")
            assert page and page["id"] == SKILL
            state.setdefault("skill_pages", []).append(page["content"])
            if page["has_more"]:
                return issue(("skill", {"action": "read", "id": SKILL, "offset": page["next_offset"], "limit": 2500}))
            full_policy = "".join(state["skill_pages"])
            assert "Approved sources to an editable final" in full_policy and "export_artboard" in full_policy
            state["skill_last_index"] = index
        index -= state["skill_last_index"] - 1
        if index == 1:
            return issue(("update_plan", {"steps": [{"text": MARK, "status": "active"}]}))
        if index == 2:
            return issue(("get_canvas", {}))
        if index == 3:
            canvas = _last_tool_json(messages, "shapes")
            images = {shape["id"]: shape for shape in canvas["shapes"] if shape["type"] == "image"}
            inputs = [images[shape_id] for shape_id in state["source_ids"]]
            assert [row["name"] for row in inputs] == [row[0] for row in SOURCES]
            return issue(("create_frame", {
                "name": "木语工坊 KIGU · 静态对照", "width": 2048, "height": 1152,
                "x": max(x["x"] + x["width"] for x in inputs) + 120, "y": min(x["y"] for x in inputs),
            }))
        if index == 4:
            state["board"] = _last_tool_json(messages, "id")["id"]
            return issue(("place_image", {
                "id": state["source_ids"][1], "frame": state["board"],
                "x": 0, "y": 0, "width": 1024, "height": 1152, "crop": CROP,
            }))
        if index == 5:
            return issue(("place_image", {
                "id": state["source_ids"][0], "frame": state["board"],
                "x": 1024, "y": 0, "width": 1024, "height": 1152, "crop": CROP,
            }))
        if index == 6:
            rectangles = [
                (1023, 0, 2, 1152, "#eee7d9"), (433, 1020, 158, 60, "#f5e8ce"),
                (1457, 1020, 158, 60, "#f5e8ce"), (1787, 1096, 237, 34, "#382a21"),
            ]
            return issue(*[
                ("add_shape", {"frame": state["board"], "kind": "rect", "x": x, "y": y, "width": w, "height": h, "fill": fill})
                for x, y, w, h, fill in rectangles
            ])
        if index == 7:
            typography = [
                (434, 1027, 156, 36, "#342820", "center"), (1458, 1027, 156, 36, "#342820", "center"),
                (178, 47, 340, 35, "#fff6e1", "left"), (1796, 1098, 214, 23, "#fff6e1", "right"),
            ]
            return issue(*[
                ("add_text", {"frame": state["board"], "text": text, "font": "Noto Sans CJK SC", "font_size": size,
                              "x": x, "y": y, "width": w, "color": color, "align": align})
                for text, (x, y, w, size, color, align) in zip(LABELS, typography, strict=True)
            ])
        if index == 8:
            return issue(("view_canvas", {"ids": [state["board"]], "max_px": 1024}))
        if index == 9:
            return issue(("export_artboard", {"id": state["board"], "width": 2048, "height": 1152}))
        if index == 10:
            export = _last_tool_json(messages, "sha256")
            assert export["id"] == state["board"] and export["status"] == "done"
            assert export["width"] == 2048 and export["height"] == 1152
            state["export"] = export
            return issue(("update_plan", {"steps": [{"text": MARK, "status": "done"}]}))
        assert index in (11, 12, 13)
        return _reply(f"{RESULT} [查看 PNG 终稿]({state['export']['url']})")

    return respond


async def capture(page, board):
    return await page.evaluate((ROOT / "capture.js").read_text(), board)


@pytest.mark.asyncio
async def test_frozen_final_uses_exact_export_and_one_native_delivery(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    provider, state = local_agent
    state["respond"] = planner(state)
    store = SqliteRunStore()
    monkeypatch.setattr(provider, "_run_store", lambda: store)
    monkeypatch.setattr(providers, "ensure_run_store", lambda: store)
    monkeypatch.setattr(provider, "_mcp_headers", AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(provider, "_mcp_call_tool", LocalLlmProvider._mcp_call_tool.__get__(provider))
    origin = urlsplit(app_url)
    monkeypatch.setattr(PromptServer.instance, "port", origin.port)
    real_request = LocalLlmProvider._request_json.__get__(provider)
    scripted_request = provider._request_json
    mcp_http = []

    async def local_or_scripted_request(session, method, url, **kwargs):
        target = urlsplit(url)
        if target.path != "/comfyart/mcp":
            assert target.hostname == "fake-llm"
            return await scripted_request(session, method, url, **kwargs)
        assert target.hostname == "127.0.0.1" and target.port == origin.port
        result = await real_request(session, method, url, **kwargs)
        request = kwargs["json_body"]
        mcp_http.append({"method": request["method"], "tool": request.get("params", {}).get("name"),
                         "is_error": (result.get("result") or {}).get("isError")})
        return result

    monkeypatch.setattr(provider, "_request_json", local_or_scripted_request)
    terminal_rows = []
    broadcast = bot_turns.broadcast

    def terminal(event, payload):
        if event == "turn_done":
            terminal_rows.append(dict(payload))
        return broadcast(event, payload)

    monkeypatch.setattr(bot_turns, "broadcast", terminal)
    receipt = {
        "verified": False, "frozen_brief_sha256": digest(BRIEF.encode()), "fixture_is_scripted_local_llm": True,
        "external_requests": 0, "actual_external_cost_usd": "0", "expected_terminal": EXPECT,
    }
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1512, "height": 960}, locale="zh-CN", accept_downloads=True, service_workers="block",
        )
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        supplier_routes = []
        page.on("request", lambda r: supplier_routes.append(r.url) if "/wavespeed/run" in r.url else None)
        try:
            await page.goto(app_url + "?view=skills")
            wall = page.get_by_test_id("skills-wall")
            await wall.wait_for()
            tile = wall.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for()
            project, _ = await _bind_open_project(page)
            files = []
            for name, path, sha in SOURCES:
                data = path.read_bytes()
                assert digest(data) == sha
                files.append({"name": name, "mimeType": "image/jpeg", "buffer": data})
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(files)
            await page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip").nth(1).wait_for()
            sources = await page.evaluate("""(names) => names.map(name => {
                const editor = window.__caEditor;
                const shape = editor.getCurrentPageShapes().find(s => s.type === 'image' &&
                    editor.getAsset(s.props.assetId)?.props.name === name);
                const asset = editor.getAsset(shape.props.assetId);
                const b = editor.getShapePageBounds(shape.id);
                return {id: shape.id, x: shape.x, y: shape.y, asset: asset.id, url: asset.props.src,
                        bounds: [b.x,b.y,b.w,b.h]};
            })""", [x[0] for x in SOURCES])
            state["source_ids"] = [source["id"] for source in sources]
            for row, (_, _, sha) in zip(sources, SOURCES, strict=True):
                media = await page.request.get(urljoin(app_url, row["url"]))
                assert media.ok and digest(await media.body()) == sha
                row["sha256"] = sha
            receipt["sources"] = sources
            await page.screenshot(path=OUT / "01-real-source-composer.png")
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as send:
                await _send_text(page, BRIEF)
            sent = await send.value
            request = sent.request.post_data_json
            assert sent.status == 200 and request["text"] == BRIEF
            assert [ref["id"] for ref in request["refs"]] == state["source_ids"]
            assert request["skill"]
            done = await _wait(lambda: terminal_rows[-1] if terminal_rows else None, timeout=40)
            assert done, "No terminal turn"
            receipt["terminal"] = done
            check = done["self_check"]
            if EXPECT == "done":
                assert done["status"] == "done" and done["run"]["stop"]["code"] == "done", done
                assert (check["self_check"], check["expected"], check["generated"], check["placed"], check["missing"]) == ("pass", 1, 1, 1, 0)
                assert check["placed_ids"] == [state["board"]]
            else:
                assert EXPECT == "old-self-check-failure"
                assert done["run"]["stop"]["code"] == "stuck:self_check_failed", done
                assert (check["self_check"], check["expected"], check["generated"], check["placed"], check["missing"]) == ("fail", 1, 0, 2, 1)
            assert not await page.get_by_test_id("chat-inline-planquote").count()

            export = state["export"]
            if EXPECT == "done":
                link = page.get_by_role("link", name="查看 PNG 终稿", exact=True)
                await link.wait_for()
                assert await link.get_attribute("href") == export["url"]
                receipt["native_chat_png_link"] = True
            fetched = await page.request.get(urljoin(app_url, export["url"]))
            assert fetched.ok
            png = await fetched.body()
            with Image.open(io.BytesIO(png)) as image:
                assert image.size == (2048, 1152) and image.format == "PNG"
            assert export["sha256"] == digest(png)
            (OUT / "agent-final.png").write_bytes(png)
            receipt["delivery"] = export

            async def select():
                await page.evaluate("""(id) => {
                  const editor = window.__caEditor;
                  editor.select(id);
                  editor.zoomToSelection({animation: {duration: 0}});
                }""", state["board"])

            async def await_images(images):
                await page.wait_for_function("""(ids) => ids.every(id => {
                  const wrapper = document.querySelector(`[data-shape-id="${CSS.escape(id)}"]`);
                  return wrapper && [...wrapper.querySelectorAll("img.tl-image")].some(img => img.complete && img.naturalWidth > 0);
                })""", arg=[row["id"] for row in images])
                await page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")

            visible = await capture(page, state["board"])
            assert [row["text"] for row in visible["text"]] == list(LABELS)
            assert [row["asset"]["id"] for row in visible["images"]] == [sources[1]["asset"], sources[0]["asset"]]
            assert [row["x"] for row in visible["images"]] == [0, 1024]
            for _ in range(50):
                persisted = await page.request.get(urljoin(app_url, f"/comfyart/projects/{project}"))
                if persisted.ok:
                    project_json = await persisted.json()
                    frame = project_json["document"]["store"].get(state["board"], {})
                    if frame.get("meta", {}).get("exported", {}).get("url") == export["url"]:
                        (OUT / "project-snapshot.json").write_text(json.dumps(project_json, ensure_ascii=False, indent=2) + "\n")
                        break
                await page.wait_for_timeout(125)
            else:
                raise AssertionError("The editable final never reached the saved project")
            await select()
            await await_images(visible["images"])
            await page.screenshot(path=OUT / "02-native-final-delivered.png")
            await page.reload(wait_until="domcontentloaded")
            await page.wait_for_function("(id) => !!window.__caEditor?.getShape(id)", arg=state["board"])
            await page.locator(".lm-loader").wait_for(state="hidden")
            restored = await capture(page, state["board"])
            assert [row["text"] for row in restored["text"]] == list(LABELS)
            assert restored["images"] == visible["images"]
            assert {row["id"]: row for row in restored["sources"]} == {row["id"]: row for row in visible["sources"]}
            for row in sources:
                media = await page.request.get(urljoin(app_url, row["url"]))
                assert media.ok and digest(await media.body()) == row["sha256"]
            await select()
            await await_images(restored["images"])
            await page.screenshot(path=OUT / "03-native-final-reopened.png")
            await page.locator(".ca-top").get_by_role("button", name="导出", exact=True).click()
            dialog = page.locator(".ca-modal").filter(has_text="导出选项")
            await dialog.get_by_role("button", name="1x", exact=True).click()
            async with page.expect_download() as request:
                await dialog.get_by_role("button", name="导出", exact=True).click()
            download = await request.value
            await download.save_as(OUT / "reopened-native-1x.png")
            assert (OUT / "reopened-native-1x.png").read_bytes() == png
            assert not supplier_routes and not mock_ws["quotes"] and not mock_ws["submits"]
            assert not any(row["tool"] in {"quote_plan", "generate_image"} for row in mcp_http)
            assert all(not row["is_error"] for row in mcp_http)
            receipt.update(verified=True, board=restored, reopened_png_matches_delivery=True)
        finally:
            receipt.update(
                mcp_http=mcp_http, tool_calls=state.get("fixture_calls"), supplier_routes=supplier_routes,
                terminal=receipt.get("terminal") or terminal_rows,
                git=subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines(),
            )
            (OUT / "evidence.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2, default=str) + "\n")
            if not receipt["verified"]:
                await page.screenshot(path=OUT / "diagnostic.png", timeout=6000)
            _cancel_asks(state.get("chat") or "")
            await browser.close()
