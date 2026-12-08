"""Exercise explicit native export through ordinary Composer in both locales."""
from hashlib import sha256
import json
import re
from time import monotonic
from urllib.parse import urljoin

from playwright.async_api import async_playwright
import pytest

from ComfyArt.api.mcp_tools import canvas as canvas_tools

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from prior_export_helpers import OUT, SOURCE, SOURCE_SHA, PUBLISHED_CROP_SHA, mcp_png, frame_delivery, wait_saved


class StandalonePlanner:
    def __init__(self):
        self.phase = "start"
        self.steps = []

    def call(self, name, arguments, next_phase):
        self.steps.append({"name":name,"arguments":arguments})
        self.phase = next_phase
        reply = shared._calls((name,arguments))
        reply["choices"][0]["message"]["tool_calls"][0]["id"] = f"ordinary-export-{len(self.steps)}"
        return reply

    def respond(self, messages):
        if self.phase == "start":
            assert self.prompt in shared._messages_text([m for m in messages if m.get("role") == "user"])
            return self.call("get_canvas",{},"canvas")
        if self.phase == "canvas":
            canvas = shared._last_tool_json(messages,"shapes")
            [frame] = [s for s in canvas["shapes"] if s["type"] == "frame" and s["id"] in canvas["selection"]]
            assert [frame["width"],frame["height"]] == [220,205]
            self.frame = frame["id"]
            return self.call("export_artboard",{"id":self.frame,"width":220,"height":205,"background":False},"deliver")
        if self.phase == "deliver":
            self.artifact = shared._last_tool_json(messages,"sha256")
            assert self.artifact and self.artifact["id"] == self.frame
        self.phase = "done"
        return shared._reply(self.done_copy)


@pytest.fixture(autouse=True)
def config(monkeypatch, fresh_user_dir):
    monkeypatch.setattr(shared,"Script",StandalonePlanner,raising=False)
    shared.write_settings(**{"bot-provider":"local-llm","enable-bot":True,"enable-mcp":True,
        "llm_mode":"official","llm_provider":"deepseek","agent-credits-usd":2.0,"memory-enabled":False,
        "proactive-memory":False,"proactive-skills":False,"proactive-review":False})


def visible_state_script():
    return """() => {
      const e = window.__caEditor;
      return {project:new URL(location.href).searchParams.get('project'),page:e.getCurrentPageId(),
              selected:e.getSelectedShapeIds()};
    }"""


@pytest.mark.parametrize(("key","lang","locale","prompt","done"),[
    ("zh","zh","zh-CN","导出这张画板","已导出这张 SONA 画板。"),
    ("en","en","en-US","Export this artboard as a 1× PNG.","The SONA artboard was exported."),
])
async def test_standalone_composer_exports_existing_artboard(local_app,mock_ws,scripted_llm,ws_forward,monkeypatch,key,lang,locale,prompt,done):
    planner, requests, blocked = scripted_llm
    planner.prompt,planner.done_copy = prompt,done
    assert sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA
    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width":1440,"height":900},locale=locale,service_workers="block")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"),lambda route:route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"),lambda socket:ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script(f"localStorage.setItem('comfyart.lang','{lang}');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(local_app+f"?project=ordinary-sona-export-{key}&new=1")
            await page.locator(".ca-composer__input").wait_for(state="visible")
            await page.locator(".lm-loader").wait_for(state="detached")
            project,_ = await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands,"_open_pages",lambda:dict(shared.mcp_commands._pages))
            await page.locator(".ca-dock input[type=file][accept*=image]").set_input_files(str(SOURCE))
            await page.wait_for_function(r"""() => window.__caEditor?.getCurrentPageShapes().some(s =>
              s.type === 'image' && /\/view[?]/.test(window.__caEditor.getAsset(s.props.assetId)?.props.src || ''))""")
            endpoint = urljoin(page.url,f"/api/comfyart/mcp?project={project}")
            async def mcp(name,args):
                response = await page.request.post(endpoint,data={"jsonrpc":"2.0","id":name,
                    "method":"tools/call","params":{"name":name,"arguments":args}})
                result = (await response.json())["result"]
                assert response.ok and not result["isError"], result
                return json.loads(result["content"][0]["text"])

            [source] = [s for s in (await mcp("get_canvas",{}))["shapes"] if s["type"] == "image"]
            frame = (await mcp("create_frame",{"name":"SONA · 铝镁合金","width":220,"height":205,
                "x":source["x"]+source["width"]+430,"y":source["y"]+40}))["id"]
            crop = (await mcp("place_image",{"id":source["id"],"frame":frame,"x":0,"y":0,"width":220,"height":205,
                "crop":{"left":96/2560,"top":400/1440,"right":800/2560,"bottom":1056/1440}}))["id"]
            ids = [source["id"],frame,crop]
            originals = await page.evaluate("ids=>ids.map(id=>window.__caEditor.getShape(id))",ids)
            await page.evaluate("""id=>{const e=window.__caEditor;
              e.zoomToBounds(e.getShapePageBounds(id),{targetZoom:2,animation:{duration:0}});e.select(id)}""",frame)
            await page.wait_for_function("""id => Array.from(document.querySelectorAll('[data-shape-id="'+id+'"] img.tl-image'))
              .some(i=>i.complete && i.naturalWidth===2560)""",arg=crop)
            before = await page.evaluate(visible_state_script())
            assert before["project"] == project and before["selected"] == [frame]
            assert not await page.get_by_test_id("composer-skill-chip").count()
            original_submit = canvas_tools.submit_command
            calls = []
            async def observed(action,payload,project_id,*args,**kwargs):
                result = await original_submit(action,payload,project_id,*args,**kwargs)
                row = {"tool":action,"same_project":project_id==project}
                if action == "get_canvas":
                    row["selected"] = result.get("selection")
                    row["selected_frame"] = [s for s in result.get("shapes",[]) if s["id"] == frame]
                calls.append(row)
                return result
            monkeypatch.setattr(canvas_tools,"submit_command",observed)

            composer = page.locator(".ca-composer__input")
            await composer.fill(prompt)
            assert await page.evaluate(visible_state_script()) == before
            started = monotonic()
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            sent_resp = await sent.value
            assert sent_resp.ok
            body = sent_resp.request.post_data_json
            assert not body.get("skill") and not body.get("skill_id")
            chat_url = sent_resp.url.removesuffix("/send")
            summary = {}
            for _ in range(160):
                reply = await page.request.get(chat_url,max_redirects=0)
                chat = await reply.json()
                stops = [block for message in chat.get("messages",[]) for block in message.get("blocks",[])
                         if block["type"] == "run_stop"]
                if stops and not chat["chat"]["busy"]:
                    summary = stops[-1]
                    break
                await page.wait_for_timeout(100)
            assert summary["stop"]["code"] == "done", summary
            check = summary["self_check"]
            assert check["self_check"] == "pass"
            assert check["exported_artboards"] == check["placed"] == check["expected"] == 1
            assert check["generated"] == check["missing"] == 0 and check["placed_ids"] == [frame]
            assert planner.frame == frame and len(planner.steps) == 2
            assert await page.evaluate(visible_state_script()) == before
            native_checks = [c for c in calls if c["tool"] == "get_canvas"]
            assert len(native_checks) >= 2 and all(c["same_project"] for c in calls), calls
            for item in native_checks:
                [checked] = item["selected_frame"]
                assert item["selected"] == [frame] and checked["type"] == "frame"
                assert (checked["id"],checked["width"],checked["height"]) == (frame,220,205)
            result = await mcp_png(page,planner.artifact,frame,[220,205])
            (OUT/f"{key}-standalone-export.png").write_bytes(result)
            assert sha256(result).hexdigest() == PUBLISHED_CROP_SHA
            path = urljoin(page.url,source["url"])
            image = await page.request.get(path,max_redirects=0)
            assert image.ok and sha256(await image.body()).hexdigest() == SOURCE_SHA
            project_url = urljoin(page.url,f"/api/comfyart/projects/{project}")
            saved = await wait_saved(page,project_url,ids,frame_delivery(planner.artifact))
            assert saved[ids[0]] == originals[0] and saved[crop] == originals[2]
            assert saved[frame] == {**originals[1],"meta":{**originals[1]["meta"],"exported":frame_delivery(planner.artifact)}}
            await page.get_by_text(done,exact=True).wait_for()
            await page.mouse.move(10,32)
            await page.screenshot(path=OUT/f"{key}-composer-export.jpg",type="jpeg",quality=90)
            assert not (mock_ws["quotes"] or mock_ws["uploads"] or mock_ws["submits"] or blocked)
            shared.save(f"{key}-receipt.json",{"pins":json.loads((OUT/"pins.json").read_text()),
                "prompt":prompt,"ordinary_composer_no_skill":True,"selected_frame":frame,
                "selection_page_and_project_preserved":True,"source_and_crop_unchanged":True,
                "original_sha256":SOURCE_SHA,"artifact":planner.artifact,"public_model_calls":planner.steps,
                "live_canvas_browser_checks":native_checks,"run_stop":summary["stop"],"self_check":check,
                "browser_mcp_observed":calls,"real_project_png_validated":True,
                "provider_quotes":0,"provider_uploads":0,"provider_submits":0,"external_cost_usd":0,
                "loopback_scripted_model_requests":len(requests),"turn_and_checks_ms":round((monotonic()-started)*1000)})
        except Exception:
            shared.save(f"{key}-diagnostic.json",{"phase":planner.phase,"steps":planner.steps,"requests":requests,
                "blocked":blocked,"if_emitted_self_check":locals().get("summary"),"observed":locals().get("calls")})
            await page.screenshot(path=OUT/f"{key}-diagnostic.jpg",type="jpeg")
            raise
        finally:
            await browser.close()
