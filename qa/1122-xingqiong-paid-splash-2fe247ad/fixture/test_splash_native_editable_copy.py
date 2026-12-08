"""Native, free composition from the real approved anchor and an archived Splash background."""
import asyncio
from base64 import b64decode
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

import aiohttp
from PIL import Image, ImageChops
from playwright.async_api import async_playwright, expect

from ComfyArt.api import bot_turns, providers
from ComfyArt.api.providers import AgentLlmProvider
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.local_llm import LocalLlmProvider
from server import PromptServer
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _cancel_asks, _last_tool_json, _reply, _wait, local_agent, ws_forward
from test_e2e_comment_edit import app_url, mock_ws
from test_product_packaging_quote_e2e_959 import _send_text

COPY=["星穹剑姬","全新限定 即将上线"]
TEXT="编辑现有底图。用不透明标题区盖住原有错误字样，再排入两个可编辑文字图层「星穹剑姬」和「全新限定 即将上线」。保留透明立绘原件。"
ORIGINAL_TEXT="编辑已存在的底图。用不透明标题区盖住底图自带的错误字样，再排入两个可编辑文字图层「星穹剑姬」和「全新限定 即将上线」。另一张透明立绘留在画布。"
SCOPE_WIDTH,SCOPE_HEIGHT=1080,1920
SOURCE_SHA="ca4c9b549346d008b7841673eb3c1f6a2088f5ae680b82877b34e1b2d73a7066"
HEADER_HEIGHT=340
HEADER_FILL="#261e31"
FRAME_VIEW=r"""() => {
  const editor=window.__caEditor;
  return editor.getCurrentPageShapes().map(shape=>{
    const item={id:shape.id,type:shape.type,parent:shape.parentId,x:shape.x,y:shape.y,w:shape.props.w,h:shape.props.h,opacity:shape.opacity};
    if (shape.type==='image') item.src=editor.getAsset(shape.props.assetId).props.src;
    if (shape.type==='text' || shape.type==='ca-text') item.copy=shape.props.text;
    if ('text' in shape.props && typeof shape.props.text==='string') item.copy=shape.props.text;
    if ('font' in shape.props) item.font=shape.props.font;
    if ('fill' in shape.props) item.fill=shape.props.fill;
    return item;
  });
}"""


async def before_after_bytes(ctx,base,row):
    response=await ctx.request.get(urljoin(base,row["src"]),max_redirects=0)
    assert response.ok
    return await response.body()


async def test_native_splash_one_x_and_editable_copy(app_url,mock_ws,local_agent,ws_forward,monkeypatch):
    assert os.environ.get("GATE")=="1" and os.environ["WAVESPEED_API_KEY"]=="mock-not-a-real-key"
    wording=os.environ.get("SPLASH_LAYOUT_WORDING","workaround")
    assert wording in {"original","workaround"}
    text=ORIGINAL_TEXT if wording=="original" else TEXT
    out=Path(os.environ["SPLASH_LAYOUT_OUT"])
    background=Path(os.environ["SPLASH_LAYOUT_BACKGROUND"])
    raw=background.read_bytes()
    assert sha256(raw).hexdigest()==os.environ["SPLASH_LAYOUT_BACKGROUND_SHA"]
    with Image.open(background) as image:
        assert image.size==(1080,1920) and image.format in {"JPEG","PNG"}
        mime="image/jpeg" if image.format=="JPEG" else "image/png"
    alpha=Path(os.environ["SPLASH_LAYOUT_ALPHA"]).read_bytes()
    assert sha256(alpha).hexdigest()==SOURCE_SHA
    provider,state=local_agent
    store=SqliteRunStore()
    monkeypatch.setattr(provider,"_run_store",lambda:store)
    monkeypatch.setattr(providers,"ensure_run_store",lambda:store)
    monkeypatch.setattr(provider,"_mcp_headers",AgentLlmProvider._mcp_headers)
    monkeypatch.setattr(provider,"_mcp_call_tool",LocalLlmProvider._mcp_call_tool.__get__(provider))
    origin=urlsplit(app_url)
    supplier=urlsplit(os.environ["WAVESPEED_BASE_URL"])
    monkeypatch.setattr(PromptServer.instance,"port",origin.port)
    native_http=aiohttp.ClientSession._request
    native_events=bot_turns.broadcast
    native_request=LocalLlmProvider._request_json.__get__(provider)
    fake_request=provider._request_json
    calls=Counter()
    terminal=[]
    assembly={}
    frame_pos={"x":1600,"y":0}
    title_params={"text":COPY[0],"x":100,"y":81,"width":880,"font_size":105,
                  "font":"Noto Serif CJK SC","color":"#f9efd7","align":"center"}
    subtitle_params={"text":COPY[1],"x":120,"y":215,"width":840,"font_size":48,
                     "font":"Noto Sans CJK SC","color":"#e8dcfa","align":"center"}

    def planner(messages,phase):
        if phase==0:
            return _calls(("create_frame",{"name":"星穹剑姬 · 开屏","width":SCOPE_WIDTH,"height":SCOPE_HEIGHT,**frame_pos}))
        if phase==1:
            assembly["frame"]=_last_tool_json(messages,"id")["id"]
            return _calls(("update_shapes",{"updates":[{"id":assembly["background"],"frame":assembly["frame"],
                                                       "width":SCOPE_WIDTH,"height":SCOPE_HEIGHT,**frame_pos}]}))
        if phase==2:
            return _calls(("add_shape",{"kind":"rect","x":0,"y":0,"width":SCOPE_WIDTH,
                                         "height":HEADER_HEIGHT,"fill":HEADER_FILL,"frame":assembly["frame"]}))
        if phase==3:
            assembly["cover"]=_last_tool_json(messages,"id")["id"]
            return _calls(("add_text",{**title_params,"frame":assembly["frame"]}))
        if phase==4:
            assembly["title"]=_last_tool_json(messages,"id")["id"]
            return _calls(("add_text",{**subtitle_params,"frame":assembly["frame"]}))
        assert phase in {5,6}
        if phase==5:
            assembly["subtitle"]=_last_tool_json(messages,"id")["id"]
        return _reply("已把两行文案放进开屏的可编辑文字图层，原背景和透明立绘保留。")

    async def loopback(session,method,url,*args,**kwargs):
        u=urlsplit(str(url))
        assert u.scheme=="http" and u.hostname=="127.0.0.1"
        assert method.upper()!="POST" or u.netloc!=supplier.netloc, "No paid-tool requests in layout"
        kwargs["allow_redirects"]=False
        return await native_http(session,method,url,*args,**kwargs)

    async def mcp_request(session,method,url,**kwargs):
        u=urlsplit(url)
        if u.path!="/comfyart/mcp":
            return await fake_request(session,method,url,**kwargs)
        assert u.netloc==origin.netloc
        body=kwargs["json_body"]
        if body["method"]=="tools/call":
            calls[body["params"]["name"]]+=1
        return await native_request(session,method,url,**kwargs)

    def broadcast(event,payload):
        if event=="turn_done":
            terminal.append(dict(payload))
        return native_events(event,payload)

    state["respond"]=planner
    monkeypatch.setattr(aiohttp.ClientSession,"_request",loopback)
    monkeypatch.setattr(provider,"_request_json",mcp_request)
    monkeypatch.setattr(bot_turns,"broadcast",broadcast)
    async with async_playwright() as play:
        browser=await play.chromium.launch(executable_path="/usr/bin/chromium")
        context=await browser.new_context(viewport={"width":1440,"height":930},locale="zh-CN",accept_downloads=True,service_workers="block")
        browser_media=[]
        async def route_handler(route):
            request=route.request
            addr=urlsplit(request.url)
            if addr.scheme in {"http","https"} and addr.hostname!="127.0.0.1":
                return await route.abort()
            if request.method=="POST" and addr.path.endswith("/wavespeed/run"):
                browser_media.append(True)
                return await route.abort()
            return await route.continue_()
        await context.route("**/*",route_handler)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"),lambda socket:ws_forward.append(socket))
        page=await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(app_url+f"?project={uuid4().hex[:8]}&new=1")
            await expect(page.locator(".ca-composer")).to_be_visible(timeout=15000)
            await _bind_open_project(page)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files([
                {"name":"accepted-alpha-source.png","mimeType":"image/png","buffer":alpha},
                {"name":"splash-background"+background.suffix,"mimeType":mime,"buffer":raw},
            ])
            await page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip").nth(1).wait_for(timeout=12000)
            shapes=await page.evaluate(FRAME_VIEW)
            for shape in [s for s in shapes if s["type"]=="image"]:
                image=await before_after_bytes(context,app_url,shape)
                if image==alpha: assembly["alpha"]=shape["id"]
                elif image==raw: assembly["background"]=shape["id"]
            assert set(assembly)=={"alpha","background"}
            async with page.expect_response(lambda response: response.request.method=="POST" and response.url.endswith("/send")) as posted:
                await _send_text(page,text)
            sent = await posted.value
            assert sent.ok and sent.request.post_data_json["text"]==text
            done=await _wait(lambda:terminal[-1] if terminal else None,timeout=25)
            (out/"terminal.json").write_text(json.dumps({"wording":wording,"turn":done,"calls":calls},ensure_ascii=False,indent=2)+"\n")
            assert done and done["status"]=="done" and calls["add_text"]==2
            assert calls["create_frame"]==calls["update_shapes"]==calls["add_shape"]==1
            assert not calls["generate_image"] and not browser_media and not mock_ws["submits"]
            expected={shape["id"]:shape for shape in await page.evaluate(FRAME_VIEW)}
            frame=expected[assembly["frame"]]
            assert (frame["w"],frame["h"])==(SCOPE_WIDTH,SCOPE_HEIGHT)
            layer=expected[assembly["background"]]
            assert layer["parent"]==frame["id"] and (layer["x"],layer["y"],layer["w"],layer["h"])==(0,0,SCOPE_WIDTH,SCOPE_HEIGHT)
            cover=expected[assembly["cover"]]
            assert cover["parent"]==frame["id"] and (cover["x"],cover["y"],cover["w"],cover["h"])==(0,0,SCOPE_WIDTH,HEADER_HEIGHT)
            assert cover["fill"].casefold()==HEADER_FILL and cover["opacity"]==1
            assert all(expected[assembly[k]]["parent"]==frame["id"] and expected[assembly[k]]["copy"]==copy
                       for k,copy in zip(("title","subtitle"),COPY,strict=True))
            assert await before_after_bytes(context,app_url,layer)==raw
            assert await before_after_bytes(context,app_url,expected[assembly["alpha"]])==alpha
            # Wait for the normal project autosave, then verify the same layer IDs and font names on reopen.
            async def saved_state():
                project=await page.evaluate("() => new URL(location.href).searchParams.get('project')")
                resp=await context.request.get(urljoin(app_url,f"/comfyart/projects/{project}"))
                body=await resp.text()
                return resp.ok and all(assembly[k] in body for k in ("cover", "title", "subtitle"))
            async with asyncio.timeout(15):
                while not await saved_state():
                    await asyncio.sleep(0.1)
            await page.reload()
            await page.locator('.tl-canvas').first.wait_for(timeout=18000)
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))",arg=list(assembly.values()))
            restored={shape["id"]:shape for shape in await page.evaluate(FRAME_VIEW)}
            for name,copy in zip(("title","subtitle"),COPY,strict=True):
                before,after=expected[assembly[name]],restored[assembly[name]]
                assert after["copy"]==copy and after["parent"]==frame["id"]
                assert (after["x"],after["y"],after.get("font"))==(before["x"],before["y"],before.get("font")), (before,after)
            assert restored[assembly["cover"]]==expected[assembly["cover"]], (restored[assembly["cover"]],expected[assembly["cover"]])
            assert await before_after_bytes(context,app_url,restored[assembly["background"]])==raw
            assert await before_after_bytes(context,app_url,restored[assembly["alpha"]])==alpha
            expected=restored
            await page.locator(".lm-loader").wait_for(state="hidden",timeout=15000)
            await page.evaluate("""id => { const editor=window.__caEditor; editor.select(id); editor.zoomToSelection({animation:{duration:0}}); }""",frame["id"])
            await page.evaluate("() => document.fonts.ready")
            await page.screenshot(path=out/"native-splash-editable-screen.png")
            export_work=page.evaluate("""async id => {
              const e=window.__caEditor;
              const data=await e.toImage([id],{format:'png',scale:1,pixelRatio:1,padding:0,background:false});
              return await new Promise((resolve,reject) => {
                const reader=new FileReader();
                reader.onload=()=>resolve(reader.result.split(',')[1]);
                reader.onerror=()=>reject(reader.error);
                reader.readAsDataURL(data.blob);
              });
            }""",frame["id"])
            exported=await asyncio.wait_for(export_work,timeout=18)
            export_path=out/"splash-editable-copy-export-1x.png"
            export_path.write_bytes(b64decode(exported,validate=True))
            with Image.open(export_path) as rendered, Image.open(background) as original:
                assert rendered.size==(SCOPE_WIDTH,SCOPE_HEIGHT)
                region=(0,HEADER_HEIGHT+1,SCOPE_WIDTH,SCOPE_HEIGHT)
                image_diff=ImageChops.difference(rendered.convert('RGB').crop(region),original.convert('RGB').crop(region))
                assert image_diff.getbbox() is None
                assert rendered.convert('RGB').getpixel((40,180))==(38,30,49)
            result={"verified":True,"source_sha256":SOURCE_SHA,"background_sha256":sha256(raw).hexdigest(),
                    "same_background_retained":True,"native_call_counts":calls,"external_cost_usd":0,
                    "wording":wording,"input":text,
                    "exact_copy":COPY,"editable_text_shapes":[expected[assembly["title"]],expected[assembly["subtitle"]]],
                    "originals_and_artboard_ids":assembly,"reopened":True,"frame_pixels":[1080,1920],
                    "opaque_header_height_px":HEADER_HEIGHT,"pixels_changed_below_header":0,
                    "export_sha256":sha256(export_path.read_bytes()).hexdigest()}
            (out/"receipt.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
        finally:
            _cancel_asks(state.get("chat") or "")
            await browser.close()
