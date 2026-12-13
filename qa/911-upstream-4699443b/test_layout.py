import os, json, re, base64
from pathlib import Path
from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws, pw
from test_product_packaging_quote_e2e_959 import _bind_open_project, ws_forward
from ComfyArt.api.mcp_commands import submit_command

async def test_geometry(app_url, mock_ws, ws_forward):
    out=Path(os.environ['LAYOUT_SHOTS'])
    facts={'tree': os.environ['CAPTURE_REVISION']}
    write_settings(**{'enable-mcp':True})
    async with pw.async_playwright() as p:
        browser=await p.chromium.launch()
        ctx=await browser.new_context(viewport=dict(width=1480,height=940))
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: ws_forward.append(ws))
        pg=await ctx.new_page()
        await pg.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
        await pg.goto(app_url)
        await pg.get_by_test_id('rail-skills').wait_for()
        await pg.mouse.click(28,83)
        await pg.locator(".tl-canvas").wait_for()
        await pg.wait_for_function("!!window.__caEditor")
        await pg.wait_for_timeout(1200)
        for i in range(3):
            if await pg.locator(".ca-modal").count():
                await pg.keyboard.press("Escape")
                await pg.wait_for_timeout(300)
        project,_=await _bind_open_project(pg)
        async def run(js):
            return await pg.evaluate("() => {const e=window.__caEditor;"+js+"}")
        async def shot(tag):
            await pg.wait_for_timeout(350)
            await pg.screenshot(path=out/(tag+".png"))
            (out/'geometry.json').write_text(json.dumps(facts,indent=2)+'\n')
        async def reset():
            await run("e.selectNone();e.deleteShapes([...e.getCurrentPageShapeIds()]);e.setCamera({x:0,y:0,z:1})")
        await reset()
        await run("""e.createShapes([{type:'ca-shape', id:'shape:a',x:220,y:260,props:{w:180,h:130,fill:'#207E84'}},
        {type:'ca-shape',id:'shape:b',x:570,y:365,props:{w:200,h:175,fill:'#E5AE56'}}]);""")
        bounds="const b=e.getShapePageBounds('shape:a');return [b.x,b.y,b.w,b.h]"
        facts['before']=await run(bounds)
        snap=await submit_command('view_canvas',{'ids':['shape:a','shape:b']},project,timeout=12)
        (out/'snapshot.png').write_bytes(base64.b64decode(snap.pop('png')))
        facts['snapshot']=snap
        facts['after']=await run(bounds)
        await run("e.select('shape:a')")
        await shot("bounds")
        await reset()
        await run("""e.createShape({type:'ca-text',id:'shape:text',x:300,y:5000,props:{size:36,h:40,w:430,autoSize:false,text:'International Typography\\nExhibition 2026\\n18–24 September'}})""")
        await pg.wait_for_function("window.__caEditor.getCulledShapes().has('shape:text')")
        await pg.wait_for_timeout(200)
        text="const s=e.getShape('shape:text');return [s.props.h,document.querySelector('.ca-text__box')?.scrollHeight,e.getCulledShapes().has(s.id)]"
        facts['offscreen']=await run(text)
        await run("e.setCamera({x:0,y:-4700,z:1})")
        await pg.wait_for_function("!window.__caEditor.getCulledShapes().has('shape:text')")
        await pg.wait_for_timeout(300)
        facts['visible']=await run(text)
        await run("e.select('shape:text')")
        await shot('text')
        await reset()
        points=await run("""e.createShape({type:'frame',id:'shape:board',x:180,y:150,props:{name:'Artboard',w:790,h:515}});e.setCurrentTool('ca-shape');
        return [[380,350],[665,350],[845,475]].map(([x,y])=>{let p=e.pageToScreen({x,y});return [p.x,p.y]})""")
        await pg.mouse.click(*points[0])
        await pg.wait_for_timeout(200)
        await run("e.selectNone();e.setCurrentTool('ca-shape')")
        await pg.mouse.move(*points[1]);await pg.mouse.down()
        await pg.mouse.move(*points[2],steps=8);await pg.mouse.up()
        await pg.wait_for_timeout(250)
        facts['drawn']=await run("return e.getCurrentPageShapes().filter(s=>s.type==='ca-shape').map(s=>{const b=e.getShapePageBounds(s);return [s.parentId,b.x,b.y,b.w,b.h]})")
        await shot('draw')
        await reset()
        facts['existing']=await run("""const c=e.getViewportPageBounds().center; e.createShape({id:'shape:ref',type:'ca-shape',x:c.x-250,y:c.y+550,props:{w:500,h:300,fill:'#207E84'}});return [c.x-250,c.y+550,500,300]""")
        slides=await submit_command("create_slides",dict(title="Field notes",slides=[dict(title="Spring collection",bullets=["Colour palette","Seasonal materials"]),dict(title="Release schedule",bullets=["Preview","Public launch"])]),project,timeout=10)
        assert len(slides['frames'])==2
        await pg.wait_for_timeout(400)
        facts['slides']=await run("e.zoomToFit();return e.getCurrentPageShapes().filter(s=>s.type==='frame').map(s=>[s.x,s.y,s.props.w,s.props.h])")
        facts['quotes']=len(mock_ws['quotes']);facts['submits']=len(mock_ws['submits'])
        await shot('slides')
        await browser.close()
    checks={'snapshot':facts['after']==facts['before']==[220,260,180,130],
            'text':facts['visible'][0]==facts['visible'][1]>100,
            'drawing':facts['drawn']==[['shape:board',220,250,320,200],['shape:board',665,350,180,125]],
            'slides':all(x>=facts['existing'][0]+500 for x,_,_,_ in facts['slides'])}
    assert all(checks.values()),checks
