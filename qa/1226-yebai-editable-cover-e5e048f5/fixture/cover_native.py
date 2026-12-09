"""Build a native editable QA cover from the archived B work selected in History."""
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from time import monotonic
from urllib.parse import parse_qs, urljoin, urlsplit

from PIL import Image
from test_e2e_create_entry_650 import _listing

HERE = Path(__file__).parent
LAYOUT = json.loads(Path(os.environ["YEBAI_COVER_LAYOUT"]).read_text())
OUT = Path(os.environ["YEBAI_ARTIFACTS"])
SIZE = (1536, 2048)
MOBILE = (390, 520)
LEFT_SHA = "0b3c4e51f9d93905c2154a27ab7edf0dd0871745733a2d84fa1b42fa0ff32d1e"
BRAND = HERE / "brand-palette.json"
LEFT = Path(os.environ["YEBAI_LOVART_B"])


def sha(data):
    return sha256(data).hexdigest()


def report(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def png_size(data):
    with Image.open(BytesIO(data)) as image:
        assert image.format == "PNG"
        return image.size


async def make_cover(page, app_url, chosen, boards, sockets, before_measure, measure, bind_project, *, same_project_history=True):
    from ComfyArt.api import mcp_commands
    assert json.loads(BRAND.read_text())["palette"] == LAYOUT["palette"]
    assert sha(LEFT.read_bytes()) == LEFT_SHA
    project, = parse_qs(urlsplit(page.url).query)["project"]
    mcp_url = urljoin(app_url, f"/api/comfyart/mcp?project={project}")
    store_url = urljoin(app_url, f"/api/comfyart/projects/{project}")
    tools = []

    async def native(tool, args):
        response = await page.request.post(mcp_url, data={"jsonrpc":"2.0","id":len(tools)+1,
                "method":"tools/call","params":{"name":tool,"arguments":args}}, timeout=45000)
        rpc = await response.json()
        assert response.ok and "error" not in rpc and not rpc["result"].get("isError"), (tool, rpc)
        content = rpc["result"]["content"]
        body = json.loads(content[0]["text"])
        if tool == "view_canvas":
            image, = [part for part in content if part["type"] == "image"]
            clip = b64decode(image["data"], validate=True)
            assert png_size(clip) == MOBILE
            body["preview_png_sha256"] = sha(clip)
            body["preview_media_size"] = list(MOBILE)
            (OUT/"cover-mobile-390.png").write_bytes(clip)
        tools.append({"name":tool,"arguments":args,"result":body})
        report("cover-native-tools.json",tools)
        return body

    async def read_store(tab):
        req=await tab.request.get(store_url,max_redirects=0)
        assert req.ok
        return (await req.json())["document"]["store"]

    async def load_originals(tab, store):
        hashes=[]
        for board in boards:
            source=store[board["shape"]]
            asset=store[source["props"]["assetId"]]
            uri=urljoin(app_url,asset["props"]["src"])
            assert urlsplit(uri).hostname == "127.0.0.1"
            response=await tab.request.get(uri,max_redirects=0)
            assert response.ok
            hashes.append(sha(await response.body()))
        return hashes

    await bind_project(page)
    for _ in range(100):
        before=await read_store(page)
        if all(board["shape"] in before and board["asset"] in before for board in boards):
            break
        await page.wait_for_timeout(100)
    else:
        raise AssertionError("the three source shapes/assets did not autosave")
    source_hashes=await load_originals(page,before)
    assert source_hashes == [row["sha256"] for row in boards]
    assert chosen["digest"] == source_hashes[1] and chosen["shape_id"] == boards[1]["shape"]
    source_shape = before[chosen["shape_id"]]
    source_asset = before[source_shape["props"]["assetId"]]
    assert [source_asset["props"][key] for key in ("w","h")] == LAYOUT["source_size"]
    x=round(max(before[row["shape"]]["x"]+before[row["shape"]]["props"]["w"] for row in boards)+400)
    y=round(min(before[row["shape"]]["y"] for row in boards))
    frame=(await native("create_frame",{"name":LAYOUT["name"],"x":x,"y":y,
                                        "width":SIZE[0],"height":SIZE[1]}))["id"]
    seen={}
    palette=LAYOUT["palette"]
    for rect in LAYOUT["under_photo"]:
        role=rect["role"]
        seen[(await native("add_shape",{"frame":frame,"kind":"rect","fill":palette[role],
              **{k:v for k,v in rect.items() if k!="role"}}))["id"]]=("ca-shape",role)
    left, top, right, bottom=LAYOUT["source_px"]
    width, height=LAYOUT["source_size"]
    crop={"left":left/width,"top":top/height,"right":right/width,"bottom":bottom/height}
    picture=(await native("place_image",{"frame":frame,"id":chosen["shape_id"],
                                        **LAYOUT["picture"],"crop":crop}))["id"]
    seen[picture]=("image","B")
    for rect in LAYOUT["over_photo"]:
        role=rect["role"]
        seen[(await native("add_shape",{"frame":frame,"kind":"rect","fill":palette[role],
              **{k:v for k,v in rect.items() if k!="role"}}))["id"]]=("ca-shape",role)
    for line in LAYOUT["text"]:
        seen[(await native("add_text",{"frame":frame,"color":palette["text"],**line}))["id"]]=("ca-text",line["text"])
    await page.evaluate("""async id => {
        await document.fonts.ready;
        const e=window.__caEditor;
        e.zoomToBounds(e.getShapePageBounds(id),{animation:{duration:0}});
        e.selectNone();
        await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    }""",frame)
    await page.screenshot(path=OUT/"06-native-portrait-cover.jpg",type="jpeg",quality=88,mask=[page.get_by_test_id("ws-balance")],mask_color="#ddd")
    await page.evaluate("id => {window.__caEditor.select(id)}",picture)
    await page.screenshot(path=OUT/"07-linked-native-image-crop.jpg",type="jpeg",quality=86,mask=[page.get_by_test_id("ws-balance")],mask_color="#ddd")
    await page.evaluate("() => {window.__caEditor.selectNone()}")

    async def raster(size,name):
        result=await native("export_artboard",{"id":frame,"width":size[0],"height":size[1]})
        assert result["status"]=="done" and result["format"]=="png"
        url=urljoin(app_url,result["url"])
        assert urlsplit(url).hostname == "127.0.0.1"
        response=await page.request.get(url,max_redirects=0)
        assert response.ok
        data=await response.body()
        assert png_size(data)==size and sha(data)==result["sha256"]
        (OUT/name).write_bytes(data)
        return data,result

    mobile_result=await native("view_canvas",{"ids":[frame],"max_px":520,
            "crop":{"x":0,"y":0,"width":SIZE[0],"height":SIZE[1]}})
    mobile=(OUT/"cover-mobile-390.png").read_bytes()
    output,result=await raster(SIZE,"cover-native-1x.png")
    for _ in range(100):
        snapshot=await read_store(page)
        if set(seen).issubset(snapshot) and snapshot.get(frame,{}).get("meta",{}).get("exported",{}).get("url")==result["url"]:
            break
        await page.wait_for_timeout(100)
    else:
        raise AssertionError("cover and native 1x export did not persist")
    assert {key for key,shape in snapshot.items() if shape.get("parentId")==frame} == set(seen)
    for key,(kind,content) in seen.items():
        record=snapshot[key]
        assert record["type"]==kind and record["parentId"]==frame
        if kind=="ca-shape":
            assert record["props"]["fill"]==palette[content]
        if kind=="ca-text":
            assert record["props"]["text"]==content and record["props"]["color"]==palette["text"]
    assert snapshot[picture]["props"]["assetId"]==source_asset["id"]
    assert snapshot[picture]["props"]["crop"]=={
        "topLeft":{"x":crop["left"],"y":crop["top"]},
        "bottomRight":{"x":crop["right"],"y":crop["bottom"]},
    }
    assert [snapshot[picture]["props"][key] for key in ("w","h")]==[LAYOUT["picture"]["width"],LAYOUT["picture"]["height"]]
    assert all(snapshot[row["shape"]]==before[row["shape"]] and
               snapshot[row["asset"]]==before[row["asset"]] for row in boards)
    assert await load_originals(page,snapshot)==source_hashes

    browser=page.context.browser
    context=await browser.new_context(viewport={"width":1480,"height":930},locale="zh-CN",
                                      accept_downloads=True,service_workers="block")
    await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"),lambda route:route.abort())
    local_sockets=[]
    def websocket(socket):
        sockets.append(socket)
        local_sockets.append(socket)
    await context.route_web_socket(re.compile(r"/ws(\?|$)"),websocket)
    try:
        cold=await context.new_page()
        await cold.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        await cold.route("**/api/userdata?dir=*",_listing)
        await cold.goto(urljoin(app_url,f"?project={project}"))
        await cold.wait_for_function("ids=>ids.every(id=>window.__caEditor?.getShape(id))",
                                     arg=[frame,*seen,*[row["shape"] for row in boards]],timeout=25000)
        await cold.locator(".lm-loader").wait_for(state="detached",timeout=15000)
        await cold.evaluate("async id=>{await document.fonts.ready;window.__caEditor.select(id)}",frame)
        await cold.get_by_title("导出画板",exact=True).click()
        dialog=cold.locator(".ca-modal__card").filter(has_text="导出选项")
        await dialog.get_by_role("button",name="PNG",exact=True).click()
        await dialog.get_by_role("button",name="1x",exact=True).click()
        await dialog.get_by_role("checkbox").uncheck()
        await cold.screenshot(path=OUT/"08-cold-toolbar-1x.jpg",type="jpeg",quality=84,mask=[cold.get_by_test_id("ws-balance")],mask_color="#ddd")
        start=monotonic()
        async with cold.expect_download() as pending:
            await dialog.get_by_role("button",name="导出",exact=True).click()
        download=await pending.value
        destination=OUT/"cover-cold-toolbar-1x.png"
        await download.save_as(destination)
        reopened=destination.read_bytes()
        elapsed=round((monotonic()-start)*1000)
        assert png_size(reopened)==SIZE and reopened==output
        final=await read_store(cold)
        assert all(final[key]==snapshot[key] for key in [frame,*seen])
        assert await load_originals(cold,final)==source_hashes
    finally:
        await context.close()
        for socket in local_sockets:
            if socket in sockets:
                sockets.remove(socket)
    after_measure=measure()
    for key in ("supplier_submits","uploads","supplier_prices","generation_commands"):
        assert after_measure[key]==before_measure[key]
    report("cover-receipt.json",{
        "pins":json.loads((HERE/"replay-base/pin.json").read_text()),"qa_choice":"B",
        "same_project_history":same_project_history,"archived_originals_remain_byte_equal_sha256":source_hashes,
        "lovart_historical_B_direction_reference_sha256":LEFT_SHA,
        "source_authorship":"original real ComfyArt B direction board, native crop from a text-free panel",
        "source_asset_id":source_asset["id"],"selected_board_shape":chosen["shape_id"],
        "native_editable_image_shape":picture,"source_crop_px":LAYOUT["source_px"],"native_frame":frame,
        "native_independent_child_shapes":seen,"color_roles":palette,"mobile_png_sha256":sha(mobile),
        "mobile_sizes":MOBILE,"mobile_preview_tool":"view_canvas","first_1x_sha256":sha(output),"cold_toolbar_1x_sha256":sha(reopened),
        "px":SIZE,"toolbar_download_ms":elapsed,
        "local_media_route_delta_during_cover":{key:0 for key in ("supplier_submits","uploads","supplier_prices","generation_commands")},
        "external_provider_cost_usd":0,"formal_stage_two_generation_or_release":False,
    })
