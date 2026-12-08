"""Proof of an exact, no-crop Pulse static resize and editable type repair."""
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin

from PIL import Image, ImageChops
from playwright.async_api import async_playwright
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws
from test_skill_e2e_portrait_studio import ws_forward

ROOT=Path(__file__).resolve().parent.parent
CASE=json.loads((ROOT/"case.json").read_text())
OUT=Path(os.environ["PULSE_NATIVE_OUT"])
PINS=["cab4557fec223042f625e2ec28fa5f4b2fe2d815","83f6015edc36081c3ca34f221c6553316a8434b0","bfb5aa1fd3ef4ba5900bf351c91148741928fe20"]
W,H=CASE["target"]
Y_FADE=1434
ORIGINAL_TEXT_BOX=(72,1565,1080,1818)
SAFE=[88,89,1064,1958]
WHOLE={"left":0,"top":0,"right":1,"bottom":1}
INK=["#f1f7fb","#edf4fb","#8ddcf0"]
COPY=["PULSE 09","· WINTER LIVE","2026.12.20 SHANGHAI"]
FADE=[
    {"offset":0,"color":"#07131f00"},
    {"offset":0.095,"color":"#07141f42"},
    {"offset":0.215,"color":"#07141fff"},
    {"offset":0.70,"color":"#0b2030"},
    {"offset":1,"color":"#060f19"},
]
CAPTURE="""ids=>Object.fromEntries(ids.map(id=>{
  const e=window.__caEditor,s=e.getShape(id),p=s.props,a=p.assetId && e.getAsset(p.assetId);
  return [id,{id,type:s.type,parent:s.parentId,x:s.x,y:s.y,w:p.w,h:s.type==='ca-text'?undefined:p.h,
    text:p.text,font:p.font,size:p.size,weight:p.weight,letter:p.letter,fillType:p.fillType,
    stops:p.stops,angle:p.angle,fill:p.fill,crop:p.crop,
    asset:a?{id:a.id,url:a.props.src,w:a.props.w,h:a.props.h}:null}];
}))"""


def digest(data):
    return sha256(data).hexdigest()


async def test_pulse_static_native_size_title_and_safe_copy(app_url,mock_ws,ws_forward):
    assert os.environ.get("GATE")=="1" and os.environ["WAVESPEED_API_KEY"]=="mock-not-a-real-key"
    assert not ({"SONA_AUTH_FILE","HTTPS_PROXY"} & os.environ.keys())
    actual=subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],text=True).splitlines()
    assert actual==PINS
    paid=CASE["source"]
    raw=Path(os.environ.get("PULSE_NATIVE_ORIGINAL",paid["path"])).read_bytes()
    assert digest(raw)==paid["sha256"]
    with Image.open(BytesIO(raw)) as im:
        assert im.format=="PNG" and list(im.size)==paid["pixels"]
        assert im.width*H==im.height*W
    assert [" ".join(COPY[:2]),COPY[-1]]==CASE["exact_copy"]
    write_settings(**{"enable-mcp":True})
    count=Counter()
    blocked=[]
    results={"verified":False,"scope":CASE["scope"],"pins":PINS,"provider_cost_usd":"0",
             "supplier_raw_size_hold":True,"archived_pending_motion_controls":CASE["motion_controls_unanswered"]}
    async with async_playwright() as pw:
        browser=await pw.chromium.launch()
        context=await browser.new_context(viewport={"width":1512,"height":960},locale="en-US",
                                          service_workers="block",accept_downloads=True)

        async def reject_media(route):
            if route.request.method=="POST" and "/wavespeed/run" in route.request.url:
                blocked.append("unexpected supplier route")
                return await route.abort()
            await route.continue_()

        await context.route("**/*",reject_media)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"),lambda socket:ws_forward.append(socket))
        page=await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(app_url+"?project=pulse-exact-static&new=1")
            await page.wait_for_function("() => !!window.__caEditor")
            project,_=await _bind_open_project(page)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files({
                "name":"archived-paid-pulse-original.png","mimeType":"image/png","buffer":raw})
            await page.get_by_test_id("user-ref-chip").wait_for(timeout=15000)
            [source]=await page.evaluate("()=>window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').map(s=>s.id)")
            archive=(await page.evaluate(CAPTURE,[source]))[source]["asset"]
            media=await page.request.get(urljoin(app_url,archive["url"]))
            assert media.ok and await media.body()==raw
            endpoint=urljoin(app_url,f"/api/comfyart/mcp?project={project}")

            async def tool(name,args):
                assert name in {"create_frame","place_image","add_shape","add_text","focus","export_artboard"}
                count[name]+=1
                reply=await page.request.post(endpoint,data={"jsonrpc":"2.0","id":sum(count.values()),
                              "method":"tools/call","params":{"name":name,"arguments":args}},timeout=38000)
                assert reply.ok
                payload=await reply.json()
                result=payload.get("result") or {}
                assert result.get("content") and not result.get("isError"),(name,payload)
                [item]=[entry for entry in result["content"] if entry["type"]=="text"]
                return json.loads(item["text"])

            async def frame(name,x):
                return (await tool("create_frame",{"name":name,"x":x,"y":0,"width":W,"height":H}))["id"]

            async def photo(board):
                return (await tool("place_image",{"id":source,"frame":board,"x":0,"y":0,"width":W,"height":H,"crop":WHOLE}))["id"]

            async def rect(board,x,y,w,h,fill):
                return (await tool("add_shape",{"frame":board,"kind":"rect","x":x,"y":y,"width":w,"height":h,
                                                "fill":fill}))["id"]

            async def export(board,name):
                row=await tool("export_artboard",{"id":board,"width":W,"height":H,"background":False})
                assert row["id"]==board and row["status"]=="done" and [row["width"],row["height"]]==[W,H]
                file=await page.request.get(urljoin(app_url,row["url"]))
                data=await file.body()
                assert file.ok and digest(data)==row["sha256"]
                with Image.open(BytesIO(data)) as im:
                    assert im.format=="PNG" and im.size==(W,H)
                    im.verify()
                (OUT/name).write_bytes(data)
                return row,data

            comparison=await frame("PULSE 09 · full-frame size baseline",980)
            base_photo=await photo(comparison)
            baseline,base=await export(comparison,"pulse-exact-full-frame-baseline.png")

            poster=await frame("PULSE 09 · editable static revision",2280)
            plate=await photo(poster)
            fade=await rect(poster,0,Y_FADE,W,H-Y_FADE,"#07141f")
            # Gradient paint and tracking use the editor's existing vector and text shape properties.
            # Layout, exact placement, other shapes and pixels are kept on the shared tool path.
            await page.evaluate("""([id,stops])=>{
              const e=window.__caEditor;
              e.updateShape({id,type:'ca-shape',props:{fillType:'linear',angle:90,stops}});
            }""",[fade,FADE])
            rule=await rect(poster,96,1857,972,3,"#40687d")
            accent=await rect(poster,96,1857,128,3,"#8ddcf0")
            ids=[]
            families=("DejaVu Sans Condensed, sans-serif","DejaVu Sans Condensed, sans-serif","DejaVu Sans Mono, monospace")
            for phrase,x,y,width,size,color,font in zip(COPY,(93,98,98),(1455,1653,1882),
                    (964,964,962),(181,114,57),INK,families,strict=True):
                ident=(await tool("add_text",{"frame":poster,"text":phrase,"x":x,"y":y,"width":width,
                                    "font_size":size,"font":font,"color":color,"align":"left"}))["id"]
                ids.append(ident)
            await page.evaluate("""ids=>{
              const e=window.__caEditor;
              ids.forEach((id,i)=>e.updateShape({id,type:'ca-text',props:{letter:[1.0,1.2,1.6][i],line:1.03}}));
            }""",ids)
            for ident in ids:
                await tool("focus",{"ids":[ident]})
                await page.get_by_role("button",name="Regular",exact=True).click(timeout=12000)
                await page.get_by_role("button",name="Bold",exact=True).click(timeout=10000)
            await page.evaluate("() => document.fonts.ready")

            delivery,data=await export(poster,"pulse-exact-editable-static.png")
            with Image.open(BytesIO(base)) as before,Image.open(BytesIO(data)) as after:
                change=ImageChops.difference(before.convert("RGB"),after.convert("RGB"))
                assert change.crop((0,0,W,Y_FADE)).getbbox() is None
                assert change.crop(tuple(ORIGINAL_TEXT_BOX)).getbbox() is not None
            tracked=[source,comparison,base_photo,poster,plate,fade,rule,accent,*ids]
            state=await page.evaluate(CAPTURE,tracked)
            for ident in (base_photo,plate):
                assert state[ident]["asset"]==archive and (state[ident]["w"],state[ident]["h"])==(W,H)
                assert state[ident]["crop"]=={"topLeft":{"x":0,"y":0},"bottomRight":{"x":1,"y":1}}
            assert state[fade]["fillType"]=="linear" and state[fade]["stops"]==FADE
            assert [state[ident]["text"] for ident in ids]==COPY
            assert all(state[ident]["weight"]==700 and state[ident]["parent"]==poster for ident in ids)
            assert all(state[ident]["x"]>=SAFE[0] and state[ident]["x"]+state[ident]["w"]<=W-86
                       and SAFE[1]<=state[ident]["y"]<=SAFE[3] for ident in ids)

            backend=urljoin(app_url,f"/api/comfyart/projects/{project}")
            await page.wait_for_function("""async ([url,ids])=>{
              const r=await fetch(url);
              if(!r.ok)return false;
              const {document}=await r.json();
              return ids.every(id=>id in document.store);
            }""",arg=[backend,tracked],timeout=16000)
            reply=await page.request.get(backend)
            saved=await reply.json()
            assert all(ident in saved["document"]["store"] for ident in tracked)
            (OUT/"project-snapshot.json").write_text(json.dumps(saved,ensure_ascii=False,indent=2)+"\n")
            ported=await page.request.put(urljoin(app_url,"/api/comfyart/projects/pulse-portable-reopen"),
                                data={"snapshot":saved,"name":"PULSE 09 · static only","covers":[]})
            assert ported.ok
            await page.goto(app_url+"?project=pulse-portable-reopen")
            await page.wait_for_function("ids=>ids.every(id=>window.__caEditor?.getShape(id))",arg=tracked,timeout=18000)
            await page.locator(".lm-loader").wait_for(state="hidden",timeout=16000)
            assert await page.evaluate(CAPTURE,tracked)==state
            proof=await page.request.get(urljoin(app_url,archive["url"]))
            assert proof.ok and await proof.body()==raw
            await page.evaluate("""id=>{const editor=window.__caEditor;editor.select(id);
                          editor.zoomToSelection({animation:{duration:0}});}""",poster)
            await page.wait_for_function("""id=>{
               const im=document.querySelector(`[data-shape-id="${CSS.escape(id)}"] img.tl-image`);
               return im?.complete&&im.naturalWidth>0;
            }""",arg=plate,timeout=14000)
            await page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
            await page.screenshot(path=OUT/"pulse-native-reopened.png")
            await page.locator(".ca-top").get_by_role("button",name="Export",exact=True).click()
            dialog=page.locator(".ca-modal").filter(has_text="Export options")
            await dialog.get_by_role("button",name="1x",exact=True).click()
            async with page.expect_download() as request:
                await dialog.get_by_role("button",name="Export",exact=True).click()
            await (await request.value).save_as(OUT/"pulse-reopened-native-1x.png")
            assert (OUT/"pulse-reopened-native-1x.png").read_bytes()==data
            assert not blocked and not mock_ws["quotes"] and not mock_ws["submits"]
            results.update(verified=True,source_original_sha256=digest(raw),source_pixels=paid["pixels"],source_crop="none",
                           ratio_preserved=True,native_geometry_scale=0.8,baseline=baseline,delivery=delivery,
                           editable_type_layers=[state[ident] for ident in ids],native_fade=state[fade],
                           pixel_identity_above_y=Y_FADE,unchanged_above_fade_pixel_count=Y_FADE*W,
                           required_safe_insets=SAFE,source_bytes_preserved_after_reopen=True,
                           native_byte_equal_after_reopened_1x=True,fresh_project_restored=True,
                           supplier_uploads=0,supplier_quotes=0,supplier_submits=0,video_submits=0)
        finally:
            results.update(tool_calls=count,blocked=blocked)
            (OUT/"evidence.json").write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n")
            if not results["verified"]:
                await page.screenshot(path=OUT/"diagnostic.png",timeout=5000)
            await browser.close()
