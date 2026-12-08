"""Reframe the paid splash on the existing artboard and retain both copy objects."""
import asyncio
from base64 import b64decode
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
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
from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws
from test_product_packaging_quote_e2e_959 import _send_text

COPY=["星穹剑姬","全新限定 即将上线"]
TEXT="裁切现有开屏底图到 1080×1920，左右各裁 4 px，底图保持原始像素。排入两个原生可编辑文字图层「星穹剑姬」和「全新限定 即将上线」。透明立绘原件保留在画布。"
PLACEMENT_TEXT="把现有开屏素材左右各裁 4 px，放入 1080×1920 画板并保留原始像素。添加可编辑标题「星穹剑姬」与副标题「全新限定 即将上线」。透明立绘原件保留在画布。"
SCOPE_WIDTH,SCOPE_HEIGHT=1080,1920
RAW_WIDTH=1088
SIDE_CROP=4
CLOSE_CROP=(208,450,910,1698)
SOURCE_SHA="ca4c9b549346d008b7841673eb3c1f6a2088f5ae680b82877b34e1b2d73a7066"
RAW_SHA="3dc02f56a6c80794ae3fc4732f70fc873b5860692313c0e61b72c0256aac89b2"
FRAME_VIEW=r"""() => {
  const editor=window.__caEditor;
  return editor.getCurrentPageShapes().map(shape=>{
    const item={id:shape.id,type:shape.type,parent:shape.parentId,x:shape.x,y:shape.y,w:shape.props.w,h:shape.props.h,opacity:shape.opacity};
    if (shape.type==='image') Object.assign(item,{src:editor.getAsset(shape.props.assetId).props.src, asset:shape.props.assetId,crop:shape.props.crop});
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


async def export_png(page,frame):
    await page.evaluate("() => document.fonts.ready")
    export_work=page.evaluate("""async id => {
      const data=await window.__caEditor.toImage([id],{format:'png',scale:1,pixelRatio:1,padding:0,background:false});
      return await new Promise((resolve,reject) => {
        const reader=new FileReader();
        reader.onload=()=>resolve(reader.result.split(',')[1]);
        reader.onerror=()=>reject(reader.error);
        reader.readAsDataURL(data.blob);
      });
    }""",frame)
    return b64decode(await asyncio.wait_for(export_work,timeout=24),validate=True)


async def browser_reference_crop(page, src):
    data=await page.evaluate("""async ({src,margin,w,h}) => {
      const image=new Image();
      image.src=src;
      await image.decode();
      const canvas=document.createElement('canvas');
      canvas.width=w;
      canvas.height=h;
      const context=canvas.getContext('2d');
      context.imageSmoothingEnabled=false;
      context.drawImage(image,margin,0,w,h,0,0,w,h);
      return canvas.toDataURL('image/png').split(',')[1];
    }""",{"src":src,"margin":SIDE_CROP,"w":SCOPE_WIDTH,"h":SCOPE_HEIGHT})
    return b64decode(data,validate=True)


async def test_native_splash_character_crop_preserves_source_copy_and_reversal(app_url,mock_ws,local_agent,ws_forward,monkeypatch):
    assert os.environ.get("GATE")=="1" and os.environ["WAVESPEED_API_KEY"]=="mock-not-a-real-key"
    out=Path(os.environ["SPLASH_LAYOUT_OUT"])
    kickoff_text=PLACEMENT_TEXT if os.environ["EXPECTED_TOOLBAR_RATIO"]=="1" else TEXT
    write_settings(**{"enable-mcp":True})
    background=Path(os.environ["SPLASH_LAYOUT_BACKGROUND"])
    raw=background.read_bytes()
    assert sha256(raw).hexdigest()==RAW_SHA
    with Image.open(background) as image:
        assert image.size==(RAW_WIDTH,SCOPE_HEIGHT) and image.format=="PNG"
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
    title_params={"text":COPY[0],"x":100,"y":105,"width":880,"font_size":124,
                  "font":"Noto Serif CJK SC","color":"#ffedd2","align":"center"}
    subtitle_params={"text":COPY[1],"x":140,"y":267,"width":800,"font_size":44,
                     "font":"Noto Sans CJK SC","color":"#eed8b8","align":"center"}

    def planner(messages,phase):
        if phase==0:
            return _calls(("create_frame",{"name":"星穹剑姬 · 开屏","width":SCOPE_WIDTH,"height":SCOPE_HEIGHT,**frame_pos}))
        if phase==1:
            assembly["frame"]=_last_tool_json(messages,"id")["id"]
            return _calls(("update_shapes",{"updates":[{"id":assembly["background"],"frame":assembly["frame"],
                                                       "width":RAW_WIDTH,"height":SCOPE_HEIGHT,
                                                       "x":frame_pos["x"]-SIDE_CROP,"y":frame_pos["y"]}]}))
        if phase==2:
            return _calls(("add_text",{**title_params,"frame":assembly["frame"]}))
        if phase==3:
            assembly["title"]=_last_tool_json(messages,"id")["id"]
            return _calls(("add_text",{**subtitle_params,"frame":assembly["frame"]}))
        if phase==4:
            assembly["subtitle"]=_last_tool_json(messages,"id")["id"]
        return _reply("开屏排版已保存。")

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
                {"name":"paid-hidream-original.png","mimeType":"image/png","buffer":raw},
            ])
            await page.locator(".ca-composer__chips").get_by_test_id("user-ref-chip").nth(1).wait_for(timeout=12000)
            shapes=await page.evaluate(FRAME_VIEW)
            for shape in [s for s in shapes if s["type"]=="image"]:
                image=await before_after_bytes(context,app_url,shape)
                if image==alpha: assembly["alpha"]=shape["id"]
                elif image==raw: assembly["background"]=shape["id"]
            assert set(assembly)=={"alpha","background"}
            async with page.expect_response(lambda response: response.request.method=="POST" and response.url.endswith("/send")) as posted:
                await _send_text(page,kickoff_text)
            sent = await posted.value
            assert sent.ok and sent.request.post_data_json["text"]==kickoff_text
            done=await _wait(lambda:terminal[-1] if terminal else None,timeout=25)
            (out/"terminal.json").write_text(json.dumps({"turn":done,"calls":calls},ensure_ascii=False,indent=2)+"\n")
            assert done and done["status"]=="done" and calls["add_text"]==2
            assert calls["create_frame"]==calls["update_shapes"]==1 and not calls["add_shape"]
            assert not calls["generate_image"] and not browser_media and not mock_ws["submits"]
            expected={shape["id"]:shape for shape in await page.evaluate(FRAME_VIEW)}
            frame=expected[assembly["frame"]]
            assert (frame["w"],frame["h"])==(SCOPE_WIDTH,SCOPE_HEIGHT)
            layer=expected[assembly["background"]]
            assert layer["parent"]==frame["id"] and (layer["x"],layer["y"],layer["w"],layer["h"])==(-SIDE_CROP,0,RAW_WIDTH,SCOPE_HEIGHT)
            assert all(expected[assembly[k]]["parent"]==frame["id"] and expected[assembly[k]]["copy"]==copy
                       for k,copy in zip(("title","subtitle"),COPY,strict=True))
            assert await before_after_bytes(context,app_url,layer)==raw
            assert await before_after_bytes(context,app_url,expected[assembly["alpha"]])==alpha
            # Wait for the normal project autosave, then verify the same layer IDs and font names on reopen.
            async def saved_state():
                project=await page.evaluate("() => new URL(location.href).searchParams.get('project')")
                resp=await context.request.get(urljoin(app_url,f"/comfyart/projects/{project}"))
                body=await resp.text()
                return resp.ok and all(shape_id in body for shape_id in assembly.values())
            async with asyncio.timeout(15):
                while not await saved_state():
                    await asyncio.sleep(0.1)
            before_export=await export_png(page,frame["id"])
            await page.reload()
            await page.locator('.tl-canvas').first.wait_for(timeout=18000)
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))",arg=list(assembly.values()))
            restored={shape["id"]:shape for shape in await page.evaluate(FRAME_VIEW)}
            for name,copy in zip(("title","subtitle"),COPY,strict=True):
                before,after=expected[assembly[name]],restored[assembly[name]]
                assert after["copy"]==copy and after["parent"]==frame["id"]
                assert (after["x"],after["y"],after.get("font"))==(before["x"],before["y"],before.get("font")), (before,after)
            assert restored[assembly["background"]]==layer
            assert await before_after_bytes(context,app_url,restored[assembly["background"]])==raw
            assert await before_after_bytes(context,app_url,restored[assembly["alpha"]])==alpha
            expected=restored
            await page.locator(".lm-loader").wait_for(state="hidden",timeout=15000)
            await page.evaluate("""id => { const editor=window.__caEditor; editor.select(id); editor.zoomToSelection({animation:{duration:0}}); }""",frame["id"])
            await page.evaluate("() => document.fonts.ready")
            await page.screenshot(path=out/"native-splash-editable-screen.png")
            reopened_export=await export_png(page,frame["id"])
            assert reopened_export==before_export
            export_path=out/"splash-editable-copy-export-1x.png"
            export_path.write_bytes(reopened_export)
            browser_crop=await browser_reference_crop(page,restored[assembly["background"]]["src"])
            with Image.open(export_path) as rendered, Image.open(background) as original, Image.open(BytesIO(browser_crop)) as browser_image:
                assert rendered.size==(SCOPE_WIDTH,SCOPE_HEIGHT) and rendered.format=="PNG"
                exact_crop=original.convert('RGBA').crop((SIDE_CROP,0,RAW_WIDTH-SIDE_CROP,SCOPE_HEIGHT))
                browser_diff=ImageChops.difference(rendered.convert('RGBA'),browser_image.convert('RGBA'))
                raw_diff=ImageChops.difference(rendered.convert('RGBA'),exact_crop)
                text_regions=[(100,105,980,260),(140,267,940,337)]
                assert all(browser_diff.crop(region).getbbox(alpha_only=False) is not None for region in text_regions)
                for region in text_regions:
                    browser_diff.paste((0,0,0,0),region)
                    raw_diff.paste((0,0,0,0),region)
                assert browser_diff.getbbox(alpha_only=False) is None
                opaque=exact_crop.getchannel("A").point(lambda alpha: 255 if alpha==255 else 0)
                red,green,blue,alpha=raw_diff.split()
                assert alpha.getbbox() is None
                assert all(ImageChops.multiply(channel,opaque).getbbox() is None for channel in (red,green,blue))
                max_roundtrip_delta=max(channel.getextrema()[1] for channel in (red,green,blue))
                assert max_roundtrip_delta<=1
                changed_semitransparent=sum(pixel!=(0,0,0,0) for pixel in raw_diff.get_flattened_data())
            result={"verified":True,"source_sha256":SOURCE_SHA,"background_sha256":sha256(raw).hexdigest(),
                    "same_background_retained":True,"native_call_counts":calls,"external_cost_usd":0,
                    "input":kickoff_text,"provider_original_pixels":[RAW_WIDTH,SCOPE_HEIGHT],
                    "artboard_remediation":"center_crop_4_px_left_and_right_without_scaling",
                    "exact_copy":COPY,"editable_text_shapes":[expected[assembly["title"]],expected[assembly["subtitle"]]],
                    "originals_and_artboard_ids":assembly,"reopened":True,"frame_pixels":[1080,1920],
                    "pixels_changed_vs_direct_browser_crop_outside_titles":0,
                    "pixels_changed_in_opaque_original_outside_titles":0,
                    "alpha_changes_outside_titles":0,
                    "browser_png_roundtrip_semitransparent_pixels":changed_semitransparent,
                    "browser_png_roundtrip_max_rgb_delta":max_roundtrip_delta,
                    "direct_browser_crop_sha256":sha256(browser_crop).hexdigest(),
                    "one_x_reopen_byte_parity":True,
                    "export_sha256":sha256(export_path.read_bytes()).hexdigest()}
            assert sha256(reopened_export).hexdigest() == "1529a2c140feb533e2d7bd761b1000d793bddd14674a9f86d52d53a817a5b5d9"
            (out/"splash-existing-baseline.png").write_bytes(reopened_export)
            project=await page.evaluate("() => new URL(location.href).searchParams.get('project')")
            endpoint=urljoin(app_url,f"/api/comfyart/mcp?project={project}")
            crop_calls=Counter()

            async def tool(name, arguments):
                assert name=="update_shapes"
                crop_calls[name]+=1
                response=await page.request.post(endpoint,data={"jsonrpc":"2.0","id":sum(crop_calls.values()),
                    "method":"tools/call","params":{"name":name,"arguments":arguments}},timeout=25000)
                assert response.ok, (name,response.status)
                reply=(await response.json())["result"]
                assert not reply.get("isError"), (name,reply)
                [data]=[item["text"] for item in reply["content"] if item["type"]=="text"]
                return json.loads(data)

            async def update_visibility(entries):
                await tool("update_shapes",{"updates":[{"id":identity,"opacity":opacity} for identity,opacity in entries]})

            l,t,r,b=CLOSE_CROP
            assert (r-l)*SCOPE_HEIGHT==(b-t)*SCOPE_WIDTH
            crop_normalized={"left":l/RAW_WIDTH,"top":t/SCOPE_HEIGHT,"right":r/RAW_WIDTH,"bottom":b/SCOPE_HEIGHT}
            await _bind_open_project(page)
            close=await page.evaluate("""([source, parent, crop, w, h])=>{
              const editor=window.__caEditor;
              const original=editor.getShape(source);
              const id='shape:qa-close-character';
              editor.createShape({id,type:'image',parentId:parent,x:0,y:0,
                props:{...original.props,w,h,crop:{topLeft:{x:crop.left,y:crop.top},
                  bottomRight:{x:crop.right,y:crop.bottom}}}});
              editor.sendToBack([id]);
              return id;
            }""",[assembly["background"],frame["id"],crop_normalized,SCOPE_WIDTH,SCOPE_HEIGHT])
            await update_visibility([(assembly["background"],0)])
            close_export=await export_png(page,frame["id"])
            close_img=Image.open(BytesIO(close_export)).convert("RGBA")
            assert close_img.size==(SCOPE_WIDTH,SCOPE_HEIGHT)
            original_row=expected[assembly["background"]]
            current={shape["id"]:shape for shape in await page.evaluate(FRAME_VIEW)}
            assert current[close]["asset"]==original_row["asset"]
            assert current[close]["crop"]=={"topLeft":{"x":crop_normalized["left"],"y":crop_normalized["top"]},
                                           "bottomRight":{"x":crop_normalized["right"],"y":crop_normalized["bottom"]}}
            assert [current[assembly[name]] for name in ("title","subtitle")]==[expected[assembly[name]] for name in ("title","subtitle")]
            assert await before_after_bytes(context,app_url,current[close])==raw

            text_ids=[assembly[name] for name in ("title","subtitle")]
            await update_visibility([(identity,0) for identity in text_ids])
            unlettered_close=Image.open(BytesIO(await export_png(page,frame["id"]))).convert("RGBA")
            await update_visibility([(identity,1) for identity in text_ids])
            assert await export_png(page,frame["id"])==close_export
            close_alpha_range=close_img.getchannel("A").getextrema()
            assert close_alpha_range[0]>=240 and close_alpha_range[1]==255
            text_boxes={
                "title":(100,105,980,267),
                "subtitle":(140,267,940,338),
            }

            def measure_ink(with_text, without_text):
                delta=ImageChops.difference(with_text,without_text)
                ink={}
                for name,box in text_boxes.items():
                    rect=delta.crop(box).getbbox(alpha_only=False)
                    assert rect is not None
                    abs_box=(rect[0]+box[0],rect[1]+box[1],rect[2]+box[0],rect[3]+box[1])
                    ink[name]={"bounds_xyxy":abs_box,"height_1x":abs_box[3]-abs_box[1],
                               "height_at_390px":round((abs_box[3]-abs_box[1])*390/SCOPE_WIDTH,2)}
                    delta.paste((0,0,0,0),box)
                assert delta.getbbox(alpha_only=False) is None
                return ink

            ink={"original":measure_ink(Image.open(BytesIO(reopened_export)).convert("RGBA"),
                                        Image.open(BytesIO(browser_crop)).convert("RGBA")),
                 "crop":measure_ink(close_img,unlettered_close)}

            await update_visibility([(close,0),(assembly["background"],1)])
            assert await export_png(page,frame["id"])==reopened_export
            await update_visibility([(close,1),(assembly["background"],0)])
            assert await export_png(page,frame["id"])==close_export
            for _ in range(100):
                snapshot=await page.request.get(urljoin(app_url,f"/comfyart/projects/{project}"))
                assert snapshot.ok
                state_on_disk=(await snapshot.json())["document"]["store"]
                if (state_on_disk.get(close,{}).get("opacity")==1
                        and state_on_disk.get(assembly["background"],{}).get("opacity")==0):
                    break
                await asyncio.sleep(.12)
            else:
                raise AssertionError("Native crop did not persist")
            await page.close()
            page=await context.new_page()
            await page.goto(app_url+f"?project={project}")
            await page.wait_for_function("ids => ids.every(id=>window.__caEditor?.getShape(id))",
                                         arg=[frame["id"],close,*text_ids],timeout=18000)
            await page.locator(".lm-loader").wait_for(state="hidden",timeout=15000)
            await _bind_open_project(page)
            await page.evaluate("""id=>{window.__caEditor.select(id).zoomToSelection({animation:{duration:0}})}""",frame["id"])
            reopened={shape["id"]:shape for shape in await page.evaluate(FRAME_VIEW)}
            assert [reopened[assembly[name]] for name in ("title","subtitle")]==[
                expected[assembly[name]] for name in ("title","subtitle")]
            assert reopened[close]["crop"]==current[close]["crop"]
            assert reopened[close]["opacity"]==1 and reopened[assembly["background"]]["opacity"]==0
            assert await before_after_bytes(context,app_url,reopened[close])==raw
            assert await before_after_bytes(context,app_url,reopened[assembly["alpha"]])==Path(os.environ["SPLASH_LAYOUT_ALPHA"]).read_bytes()
            assert await export_png(page,frame["id"])==close_export
            await page.wait_for_function("""id=>{
                const img=document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`);
                return img?.complete && img.naturalWidth>0;
            }""",arg=close,timeout=14000)
            await page.screenshot(path=out/"native-character-crop-reopened.jpg",type="jpeg",quality=90)
            await page.locator(".ca-top").get_by_role("button",name=re.compile("^(导出|Export)$")).click()
            dialog=page.locator(".ca-modal").filter(has_text=re.compile("导出|Export"))
            await dialog.get_by_role("button",name="1x",exact=True).click()
            async with page.expect_download() as pending:
                await dialog.get_by_role("button",name=re.compile("^(导出|Export)$")).click()
            toolbar_raw=(await (await pending.value).path()).read_bytes()
            toolbar_ratio=int(os.environ["EXPECTED_TOOLBAR_RATIO"])
            with Image.open(BytesIO(toolbar_raw)) as downloaded:
                assert downloaded.format=="PNG"
                assert downloaded.size==(SCOPE_WIDTH*toolbar_ratio,SCOPE_HEIGHT*toolbar_ratio)
                toolbar_pixels=downloaded.size
            if toolbar_ratio==1:
                assert toolbar_raw==close_export
            (out/"splash-toolbar-download.png").write_bytes(toolbar_raw)
            await update_visibility([(close,0),(assembly["background"],1)])
            assert await export_png(page,frame["id"])==reopened_export
            await update_visibility([(close,1),(assembly["background"],0)])
            assert await export_png(page,frame["id"])==close_export
            assert not browser_media and not mock_ws["submits"] and not mock_ws["quotes"]
            (out/"splash-character-crop-1x.png").write_bytes(close_export)
            result.update(
                native_close_crop_raw_xyxy=CLOSE_CROP, actual_frame_pixels=[1080,1920],
                close_crop_export_sha256=sha256(close_export).hexdigest(), copy_layers_unchanged_after_reopen=True,
                close_asset_is_same_verified_original=True,natively_reversible_original_bytes=True,
                both_layouts_restored_after_reopen=True,toolbar_download_byte_identical=toolbar_raw==close_export,
                toolbar_1x_control_download_pixels=toolbar_pixels,
                toolbar_download_sha256=sha256(toolbar_raw).hexdigest(),
                app_head=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                viewport_ink=ink, output_alpha_range=close_alpha_range,new_providers=0,new_spend_usd="0",
                local_only=True,mcp_commands_for_reframe=crop_calls
            )
            (out/"receipt.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
        finally:
            _cancel_asks(state.get("chat") or "")
            await browser.close()
