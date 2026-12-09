"""Reflow one editable mobile text layer through a normally imported Skill ZIP."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from PIL import Image
from playwright.async_api import async_playwright, expect

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_e2e_create_entry_650 import _listing
from test_live_delivery import SOURCE, SOURCE_SHA, canvas_fixture, traced_live_model
from test_live_product import run_composer, visual_changes
from test_live_revision import BASELINE
from test_live_spacing import MEASURE, authored_record

SIZE = (320, 748)
SLUG = 'editable-text-line-balance'
SKILL_TITLE = 'Editable Text Line Balance'
PACKAGE = Path(os.environ['SONA_SKILL_ZIP'])
ORIGINAL = 'Omnidirectional sound from a compact aluminum body.'
REFLOW = 'Omnidirectional sound\nfrom a compact aluminum body.'
TEXT_REGION = (14, 205, 306, 247)
PHOTO_Y = 252


def request_for(frame, text):
    settings = json.dumps({'updates': [{'id': text, 'text': REFLOW}]}, separators=(',', ':'))
    return (f'先用 skill(action=read) 阅读已选外部排版技能，再用 get_canvas 核对当前 {SIZE[0]}×{SIZE[1]} 手机画板 {frame}。'
            f'仅修改英文副句这一原生文本层 {text} 的断行。保留所有词句、字号、颜色、对齐、位置和 ID。'
            f'要求在 sound 后、from 前插入换行。请调用 update_shapes 一次，使用精确参数 {settings}。'
            '其他文字、商品照和按钮保留。不调用 view_canvas、不截图、不生成图片，也不新建画板。'
            f'完成后导出当前画板 {SIZE[0]}×{SIZE[1]} 的 1× PNG。工具确认完成后直接用文字汇报并结束。')


async def import_external(page):
    package = PACKAGE.read_bytes()
    await page.get_by_test_id('rail-skills').click()
    await page.get_by_test_id('skills-create-menu').click()
    await page.get_by_test_id('skills-import').click()
    await page.get_by_test_id('skill-import-zip-input').set_input_files({
        'name': f'{SLUG}.zip', 'mimeType': 'application/zip', 'buffer': package,
    })
    await page.get_by_test_id('skill-import-dialog').wait_for(state='detached')
    await page.keyboard.press('Escape')
    card = page.get_by_test_id('skills-group-yours').locator(f'[data-testid="skills-wall-card"][data-skill="{SLUG}"]')
    await card.get_by_role('heading', name=SKILL_TITLE).click()
    await expect(page.get_by_test_id('composer-skill-chip')).to_contain_text(SKILL_TITLE)
    return sha256(package).hexdigest()


def rendered_rows(rectangles):
    rows = []
    for left, top, right, bottom in sorted(rectangles, key=lambda r: (r[1], r[0])):
        if rows and abs(rows[-1][1]-top) < .75:
            old_left, old_top, old_right, old_bottom = rows[-1]
            rows[-1] = [min(left, old_left), min(top, old_top), max(right, old_right), max(bottom, old_bottom)]
        else:
            rows.append([left, top, right, bottom])
    return rows


async def test_imported_skill_reflows_one_mobile_text_layer(local_app, mock_ws, ws_forward, traced_live_model, monkeypatch):
    snapshot = json.loads((BASELINE/'delivery-proof.json').read_text())
    baseline_bytes = (BASELINE/'model-export.png').read_bytes()
    assert sha256(baseline_bytes).hexdigest() == snapshot['png_sha256']
    assert sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA
    records = snapshot['frame_and_children']
    frame, = [k for k,s in records.items() if s['type']=='frame']
    photo, = [k for k,s in records.items() if s['type']=='image']
    subtitle, = [k for k,s in records.items() if s['type']=='ca-text' and s['props']['text']==ORIGINAL]
    receipts, blocked, calls = traced_live_model

    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path='/usr/bin/chromium')
        try:
            context = await browser.new_context(viewport={'width':1440,'height':900}, locale='zh-CN',
                                                service_workers='block', accept_downloads=True)
            await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'),lambda route:route.abort())
            await context.route_web_socket(re.compile(r'/ws(\?|$)'),lambda socket:ws_forward.append(socket))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
            await page.route('**/api/userdata?dir=*',_listing)
            await page.goto(local_app)
            package_sha = await import_external(page)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands,'_open_pages',lambda:dict(shared.mcp_commands._pages))
            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files(str(SOURCE))
            await page.wait_for_function(r"""() => window.__caEditor.getCurrentPageShapes().some(s =>
                s.type === 'image' && /\/view[?]/.test(window.__caEditor.getAsset(s.props.assetId)?.props.src || ''))""")
            anchor = await page.evaluate("""({records, frame, photo}) => {
              const editor = window.__caEditor
              const source = editor.getCurrentPageShapes().find(s => s.type === 'image')
              records[frame].parentId = editor.getCurrentPageId()
              delete records[frame].meta.exported
              records[photo].props.assetId = source.props.assetId
              editor.store.put(Object.values(records))
              editor.select(frame)
              return source.id
            }""",{'records':records,'frame':frame,'photo':photo})
            project = parse_qs(urlsplit(page.url).query)['project'][0]
            endpoint = urljoin(page.url,f'/api/comfyart/mcp?project={project}')
            store_url = urljoin(page.url,f'/api/comfyart/projects/{project}')
            arguments={'id':frame,'width':SIZE[0],'height':SIZE[1]}
            start,_ = await canvas_fixture.public_export(page,endpoint,arguments)
            monkeypatch.setattr(canvas_fixture,'PUBLISHED_CROP_SHA',start['sha256'])
            assert await canvas_fixture.mcp_png(page,start,frame,list(SIZE)) == baseline_bytes
            prior = await canvas_fixture.wait_saved(page,store_url,[anchor,frame],canvas_fixture.frame_delivery(start))

            async def measure():
                await page.evaluate('id => { window.__caEditor.select(id) }',frame)
                box = await page.evaluate(MEASURE,{'frame':frame,'ids':[subtitle]})
                lines = rendered_rows(box[subtitle])
                assert len(lines) == 2, lines
                return lines

            before_lines = await measure()
            result,final = await run_composer(page,request_for(frame,subtitle),calls,skill_id=SLUG)
            monkeypatch.setattr(canvas_fixture,'PUBLISHED_CROP_SHA',result['sha256'])
            png = await canvas_fixture.mcp_png(page,result,frame,list(SIZE))
            (shared.OUT/'model-export.png').write_bytes(png)
            state = await canvas_fixture.wait_saved(page,store_url,[anchor,frame],canvas_fixture.frame_delivery(result))
            assert state[anchor] == prior[anchor]
            children = {k for k,s in state.items() if s.get('parentId')==frame}
            assert children == set(records) - {frame}
            assert {k for k,s in state.items() if s.get('type')=='frame'} == {frame}
            for key in children:
                wanted = authored_record(prior[key])
                if key == subtitle:
                    wanted = {**wanted, 'props': {**wanted['props'], 'text':REFLOW, 'rich':None}}
                assert authored_record(state[key]) == wanted, key
            assert ' '.join(state[subtitle]['props']['text'].split()) == ORIGINAL
            after_lines = await measure()
            for line in after_lines:
                assert TEXT_REGION[0] <= line[0] < line[2] <= TEXT_REGION[2]
                assert TEXT_REGION[1] <= line[1] < line[3] <= TEXT_REGION[3]
            before_widths = [round(end-start, 2) for start,_,end,_ in before_lines]
            after_widths = [round(end-start, 2) for start,_,end,_ in after_lines]
            assert min(after_widths) > min(before_widths)*2, (before_widths,after_widths)
            gap = round(PHOTO_Y - after_lines[-1][3], 2)
            assert gap >= 8, gap
            with Image.open(BytesIO(baseline_bytes)) as before, Image.open(BytesIO(png)) as after:
                bounds = visual_changes(before.convert('RGBA'),after.convert('RGBA'),(TEXT_REGION,))
                assert bounds is not None
            await canvas_fixture.reopen_project(page,f'{local_app}?project={project}',ws_forward,[frame,anchor,*children])
            download,elapsed=await canvas_fixture.ui_png(page,frame,list(SIZE),'toolbar-reopen')
            assert png == download
            assert any(call['name']=='skill' and call['ok'] and call['args'].get('action')=='read' for call in calls)
            assert not (mock_ws['quotes'] or mock_ws['uploads'] or mock_ws['submits'] or blocked)
            assert final and final['status']=='done',final
            shared.save('delivery-proof.json',{'png_sha256':result['sha256'],
                                                'frame_and_children':{k:state[k] for k in (frame,*children)}})
            shared.save('copy-polish-proof.json',{
                'size':SIZE,'before_sha256':snapshot['png_sha256'],'after_sha256':result['sha256'],
                'source_photo_sha256':SOURCE_SHA,'skill_zip_sha256':package_sha,'skill_read':True,
                'asset_reused':True,'text_layer_id_retained':True,'text_copy_preserved_after_whitespace_normalization':True,
                'before_rendered_line_widths':before_widths,'after_rendered_line_widths':after_widths,
                'caption_to_photo_gap':gap,'changed_pixel_bounds':bounds,'outside_text_region_pixels_equal':True,
                'native_reopen_png_matches':True,'toolbar_export_ms':elapsed,'media_tasks':0,
                'status':final['status'],'language_usage':receipts,
            })
        finally:
            await browser.close()
