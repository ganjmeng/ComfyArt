import asyncio,hashlib,os,json
from pathlib import Path
from io import BytesIO
from PIL import Image
from urllib.parse import urljoin,urlsplit
from test_e2e_comment_edit import app_url, mock_ws, pw
from test_e2e_create_entry_650 import _listing
from conftest import write_settings

async def test_import_cold_download(app_url,mock_ws):
    out=Path(os.environ['COLD_OUT'])
    source=Path(os.environ['COLD_SOURCE'])
    original=source.read_bytes()
    sha=lambda a:hashlib.sha256(a).hexdigest()
    assert sha(original) in ('ced1221ec3afbff4967b8a49a267a6b5a34fb54690b8abd950e8d4614f0d278a','e3511cfd8b8ac39bb5097d80d3fedae28d967879dc072f25ee4276a9bb24e2a4')
    write_settings(**{'memory-enabled':False,'proactive-memory':False,'proactive-skills':False,'proactive-review':False})
    project="naive-illustration-cold-1213"
    async def open_canvas(p,new=False):
        browser=await p.chromium.launch()
        ctx=await browser.new_context(viewport={'width':1780,'height':1260},service_workers='block',accept_downloads=True)
        pg=await ctx.new_page()
        pg.set_default_timeout(10000)
        await pg.route("**/api/userdata?dir=*",_listing)
        await pg.route("**/wavespeed/run*",lambda route:route.abort())
        await pg.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
        await pg.goto(app_url+'?project='+project+('&new=1' if new else ''))
        await pg.wait_for_function("!!window.__caEditor")
        await pg.locator(".lm-loader").wait_for(state="hidden")
        await pg.wait_for_timeout(500)
        for _ in range(3):
            if await pg.locator(".ca-modal").count():
                await pg.keyboard.press("Escape")
                await pg.wait_for_timeout(180)
        return browser,pg
    async def current(pg):
        await pg.wait_for_timeout(1500)
        await pg.screenshot(path=out/"inspect.png")
        (out/"inspect.json").write_text(str(await pg.evaluate("""()=>[Array.from(document.querySelectorAll("input[type=file]")).map(i=>[i.className,i.accept,i.outerHTML.slice(0,190)]),window.__caEditor.getCurrentPageShapes().map(s=>s.type),Array.from(document.querySelectorAll(".tl-image")).map(i=>[i.tagName,i.naturalWidth,i.complete])]""")))
        await pg.wait_for_function("Array.from(document.querySelectorAll('img.tl-image')).some(i=>i.complete&&i.naturalWidth>0)")
        return await pg.evaluate("""() => {let e=window.__caEditor;return e.getCurrentPageShapes().map(s=>{let a=e.getAsset(s.props.assetId);return {id:s.id,asset:a.id,src:a.props.src,type:s.type,name:a.props.name,size:[a.props.w,a.props.h]}})}""")
    async def shot(pg,shape,pixels,label):
        await pg.evaluate("""([id,px])=>{let e=window.__caEditor;e.selectNone();let b=e.getShapePageBounds(id);let z=px/b.w;let v=e.getViewportScreenBounds();e.setCamera({x:Math.round((v.w-px)/2)/z-b.x,y:Math.round((v.h-px)/2)/z-b.y,z})}""",[shape['id'],pixels])
        await pg.wait_for_timeout(400)
        im=pg.locator('img.tl-image').first
        box=await im.bounding_box()
        assert abs(box['width']-pixels)<1 and abs(box['height']-pixels)<1,box
        await pg.screenshot(path=out/(label+'.png'),clip=dict(x=round(box['x']),y=round(box['y']),width=pixels,height=pixels),animations='disabled')
        return box
    async with pw.async_playwright() as p:
        browser,pg=await open_canvas(p,True)
        await pg.locator(".ca-dock input[type=file][multiple]").first.set_input_files(str(source))
        [shape]=await current(pg)
        await pg.keyboard.press('Escape')
        await pg.wait_for_timeout(1600)
        await pg.screenshot(path=out/'import.png')
        url=urljoin(app_url,'/api/comfyart/projects/'+project)
        for _ in range(18):
            r=await pg.request.get(url)
            if r.ok and shape['id'] in (await r.json())['document']['store']:break
            await pg.wait_for_timeout(300)
        else: raise AssertionError("Project not saved")
        assert shape['size']==[1024,1024]
        await browser.close()
        cold,pg=await open_canvas(p)
        assert await current(pg)==[shape]
        src=urljoin(app_url,shape['src'])
        assert urlsplit(src).netloc==urlsplit(app_url).netloc
        asset=await pg.request.get(src,max_redirects=0)
        assert asset.ok and await asset.body()==original
        box=await shot(pg,shape,1024,'full-1024')
        await pg.screenshot(path=out/'cold-canvas.png')
        small=await shot(pg,shape,320,'thumbnail-320')
        await pg.mouse.click(small['x']+160,small['y']+160,button='right')
        await pg.screenshot(path=out/'menu.png')
        async with pg.expect_download() as download:
            await pg.get_by_text('Download',exact=True).last.click()
        got=Path(await (await download.value).path()).read_bytes()
        (out/'download.png').write_bytes(got)
        assert got==original and not mock_ws['quotes'] and not mock_ws['submits']
        pixels=lambda b:Image.open(BytesIO(b)).convert('RGBA').tobytes()
        assert pixels(got)==pixels(original)
        record=dict(tree=os.environ['CAPTURE_REVISION'],project=project,closed_and_relaunched=True,shape=shape,source_sha256=sha(original),download_sha256=sha(got),identical_pixels=True,screen_full=box,screen_320=small,quotes=0,submits=0)
        (out/'receipt.json').write_text(json.dumps(record,indent=2)+'\n')
        await cold.close()
