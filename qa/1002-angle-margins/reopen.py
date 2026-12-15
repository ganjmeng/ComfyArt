import json, os, subprocess, re, asyncio
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin
from playwright.async_api import async_playwright
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_skill_e2e_portrait_studio import ws_forward
from test_e2e_comment_edit import app_url, mock_ws
from conftest import write_settings
from ComfyArt.api import mcp_commands

async def test_rebuild(app_url, mock_ws, ws_forward):
    root=Path(os.environ["INPUT_ROOT"])
    out=Path(os.environ["QA_OUT"])
    assert subprocess.check_output(['git','rev-parse','HEAD','HEAD^{tree}','HEAD:dist'],text=True).split()==list(json.loads((Path(__file__).resolve().parent/'pin.json').read_text()).values())
    pairs=json.loads((root/'qa/1003-multi-angle-historical-stages/receipt.json').read_text())['stages']['qualified_finals']['pairs']
    specs={str(i):a['exact_source_panel'] for i,a in enumerate(pairs,1)}
    write_settings(**{'enable-mcp':True})
    boards={}
    refs={}
    async with async_playwright() as pw:
      for cold in (False,True):
        browser=await pw.chromium.launch(executable_path='/usr/bin/chromium')
        try:
          context=await browser.new_context(locale='zh-CN',service_workers='block')
          await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'),lambda r:r.abort())
          await context.route_web_socket(re.compile(r'/ws([?]|$)'),lambda s:ws_forward.append(s))
          page=await context.new_page()
          await page.add_init_script("localStorage.setItem('comfyart.lang','zh')")
          await page.goto(app_url+'?project=thread-board'+('' if cold else '&new=1'))
          await page.locator('.ca-composer__mode').wait_for()
          await page.locator('.lm-loader').wait_for(state='hidden')
          await page.keyboard.press('Escape')
          proj,_=await _bind_open_project(page)
          async def tool(method,**args):
            r=await page.request.post(urljoin(app_url,'/api/comfyart/mcp?project='+proj),data={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':method,'arguments':args}})
            ans=(await r.json())['result']
            assert not ans.get('isError'),ans
            return json.loads(ans['content'][0]['text'])
          if not cold:
            for key in specs:
              p=root/specs[key]['path']
              assert sha256(p.read_bytes()).hexdigest()==specs[key]['sha256']
              await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files(str(p))
              handle=await page.wait_for_function("""old=>{const e=window.__caEditor;return e.getCurrentPageShapes().find(s=>s.type==='image'&&!old.includes(s.id)&&e.getAsset(s.props.assetId)?.props.src.includes('/view?'))?.id}""",arg=list(refs.values()))
              refs[key]=await handle.json_value()
            w=h=1080
            for n,pair in enumerate(pairs,1):
              key=str(n)
              l,t,r,b=pair['source_panel_crop_xyxy_exclusive_end']
              source=str(min(n,3))
              a,d=specs[source]['pixels']
              assert r-l==b-t==1024
              fid=(await tool('create_frame',name='Cell '+key,width=w,height=h,x=6400+n*1200,y=0))['id']
              boards[key]=fid
              # Center the visible product and align contact, without resampling.
              x,y=[(28,16),(7,9),(25,24)][n-1]
              await tool('add_shape',kind='rect',frame=fid,x=0,y=0,width=w,height=h,fill='#ffffff')
              placement=await tool('place_image',frame=fid,id=refs[source],x=x,y=y,width=1024,height=1024,
                         crop=dict(left=l/a,top=t/d,right=r/a,bottom=b/d))
              assert abs(placement['scale_x']-1)<1e-6 and abs(placement['scale_y']-1)<1e-6
              for dx,dy,sw,sh,angle in [(0,0,1024,30,90),(0,994,1024,30,270),(0,0,30,1024,0),(994,0,30,1024,180)]:
                await tool('add_gradient_shape',kind='rect',frame=fid,x=x+dx,y=y+dy,width=sw,height=sh,
                     gradient=dict(type='linear',angle=angle,stops=[dict(offset=o,color='#ffffff'+a) for o,a in [(0,'ff'),(.12,'ff'),(1,'00')]]))
              if n==3:
                for dx,dy,sw,sh,alpha in [(304,954,464,54,['36','16','00']),(447,966,202,24,['83','34','00'])]:
                  await tool('add_gradient_shape',kind='ellipse',frame=fid,x=x+dx,y=y+dy,width=sw,height=sh,
                             gradient=dict(type='radial',stops=[dict(offset=o,color='#171511'+a) for o,a in zip([0,0.49,1],alpha)]))
          await page.wait_for_function('ids=>ids.every(id=>window.__caEditor.getShape(id))',arg=list(boards.values()))
          await page.evaluate('()=>document.fonts.ready')
          for key,id in refs.items():
            src=await page.evaluate('id=>{const e=window.__caEditor;return e.getAsset(e.getShape(id).props.assetId).props.src}',id)
            assert sha256(await (await page.request.get(urljoin(app_url,src))).body()).hexdigest()==specs[key]['sha256']
          snapshot=[]
          for key,fid in boards.items():
            layers=await page.evaluate('id=>{const e=window.__caEditor;return e.getSortedChildIdsForParent(id).map(k=>e.getShape(k))}',fid)
            assert len(layers)==(8 if key=='3' else 6) and layers[1]['type']=='image'
            snapshot+=layers
            rec=await tool('export_artboard',id=fid,width=w,height=h,background=False)
            data=await (await page.request.get(urljoin(app_url,rec['url']))).body()
            assert sha256(data).hexdigest()==rec['sha256']
            (out/(key+('-cold' if cold else '')+'.png')).write_bytes(data)
            if cold:
              assert data==(out/(key+'.png')).read_bytes()
              await page.evaluate('id=>{window.__caEditor.select(id)}',fid)
              await page.locator('.ca-top').get_by_role('button',name='导出',exact=True).click()
              dialog=page.locator('.ca-modal').filter(has_text='导出选项')
              await dialog.get_by_role('button',name='1x',exact=True).click()
              async with page.expect_download() as pending:
                await dialog.get_by_role('button',name='导出',exact=True).click()
              await (await pending.value).save_as(out/(key+'-toolbar.png'))
              assert data==(out/(key+'-toolbar.png')).read_bytes()
          if cold: assert snapshot==saved
          else:
            saved=snapshot
            (out/'layers.json').write_text(json.dumps(saved,ensure_ascii=False))
            for _ in range(80):
              r=await page.request.get(urljoin(app_url,'/api/comfyart/projects/'+proj))
              store=(await r.json())['document']['store'] if r.ok else {}
              if all(store.get(s['id'])==s for s in saved):break
              await asyncio.sleep(.15)
            else:raise AssertionError('save')
        finally:
          await browser.close()
          ws_forward.clear()
          mcp_commands._pages.clear()
    assert not mock_ws['submits'] and not mock_ws['quotes']
