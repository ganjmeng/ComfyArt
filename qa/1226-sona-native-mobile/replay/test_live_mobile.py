"""Build and reopen a distinct portrait SONA layout through an imported generic skill."""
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
from test_live_delivery import SOURCE, SOURCE_SHA, SIZE, canvas_fixture, traced_live_model
from test_live_product import run_composer
from test_live_revision import BASELINE, png_bytes
from test_live_spacing import MEASURE, authored_record

WIDTH = int(os.getenv('SONA_PHONE_WIDTH', '390'))
HEIGHT = 760 if WIDTH == 390 else 748
SLUG = 'editable-portrait-adaptation'
SKILL_NAME = 'Editable Portrait Adaptation'
PACKAGE = Path(os.environ['SONA_SKILL_ZIP'])
PAPER = '#EEF0F1'
INK = '#1B1B1B'
SECONDARY = '#44484B'
CROP = {'left': 0, 'top': 180/1664, 'right': 1, 'bottom': 1466/1664}
MARGIN = 22 if WIDTH == 390 else 16
INNER = WIDTH - MARGIN*2
PHOTO_HEIGHT = round(INNER*1286/2224, 4)
PHOTO = (MARGIN, 240 if WIDTH == 390 else 252, INNER, PHOTO_HEIGHT)
NAV = ('概览 Overview', '声学 Acoustics', '规格 Specs')
CTA = ('立即购买 Buy', '查看规格 View specs')
SPECS = (('铝镁合金声学腔体', 'Al-Mg enclosure'), ('360° 全向声场', 'Omnidirectional sound'),
         ('24 小时续航', '24h battery life'))
NAME = 'SONA Mini 2'
TAG_ZH = '把整个房间，变成你的声场。'
TAG_EN = 'Omnidirectional sound from a compact aluminum body.'
REFERENCE_ID = 'shape:tUnghV5EJrjIHEI7xn-Nu'


def design():
    column = INNER // 3
    rows = (462, 519, 576) if WIDTH == 390 else (429, 486, 543)
    widths = (167, 167) if WIDTH == 390 else (INNER, INNER)
    buttons = [(MARGIN, 646, widths[0], 48), (MARGIN+179, 646, widths[1], 48)] if WIDTH == 390 else [
        (MARGIN, 604, widths[0], 48), (MARGIN, 663, widths[1], 48)]
    boxes = [{'kind':'rect','x':0,'y':0,'width':WIDTH,'height':HEIGHT,'fill':PAPER},
             {'kind':'rect','x':MARGIN,'y':93,'width':INNER,'height':1,'fill':'#BAC0C3'}]
    boxes.extend({'kind':'rect','x':x,'y':y,'width':w,'height':h,
                  'fill':INK if index == 0 else PAPER, **({} if index == 0 else {'stroke':'#879095'})}
                 for index,(x,y,w,h) in enumerate(buttons))
    text = [
        ('SONA', MARGIN, 16, 124, 19, 700, INK, 'left'),
        ('CN / EN', WIDTH-MARGIN-72, 19, 72, 12, 550, SECONDARY, 'right'),
        *( (line, MARGIN+index*column, 59, column, 13 if WIDTH==390 else 12, 600, INK, 'left')
            for index,line in enumerate(NAV) ),
        ('桌面蓝牙音箱 / DESKTOP SPEAKER', MARGIN, 106, INNER, 13, 600, SECONDARY, 'left'),
        (NAME, MARGIN, 130, INNER, 38 if WIDTH==390 else 35, 700, INK, 'left'),
        (TAG_ZH, MARGIN, 177, INNER, 22 if WIDTH==390 else 20, 550, INK, 'left'),
        (TAG_EN, MARGIN, 208, INNER, 14 if WIDTH==390 else 13, 400, SECONDARY, 'left'),
    ]
    for (zh,en), y in zip(SPECS, rows):
        text.append((zh, MARGIN, y, INNER, 18, 650, INK, 'left'))
        text.append((en, MARGIN, y+24, INNER, 14, 400, SECONDARY, 'left'))
    for index, ((x,y,w,h), label) in enumerate(zip(buttons,CTA)):
        text.append((label, x+5, y+14, w-10, 15, 650, '#FFFFFF' if index==0 else INK, 'center'))
    props = ('text','x','y','width','font_size','font_weight','color','align')
    return boxes, [dict(zip(props,row)) for row in text], buttons


def prompt(anchor, origin):
    boxes, texts, _ = design()
    frame_args = {'name': f'SONA Mini 2 · Mobile {WIDTH}', 'width':WIDTH, 'height':HEIGHT,
                  'x':origin[0]+1460, 'y':origin[1]}
    photo = {'id':anchor,'x':PHOTO[0],'y':PHOTO[1],'width':PHOTO[2],'height':PHOTO[3],'crop':CROP}
    paper, *ornaments = boxes
    paper_fill = {key:value for key,value in paper.items() if key != 'fill'}
    paper_fill['gradient'] = {'type':'linear','angle':0,'stops':[{'offset':0,'color':PAPER}, {'offset':1,'color':PAPER}]}
    spec = json.dumps({'create_frame':frame_args,'add_gradient_shape':paper_fill,
                       'place_image':photo,'add_shape':ornaments,'add_text':texts},
                      ensure_ascii=False, separators=(',',':'))
    return (f'先用 skill(action=read) 读取已选的外部手机排版技能，按以下设计规格建立一张 {WIDTH}×{HEIGHT} SONA 手机画板。'
            '保留现有桌面画板和画布原图，文字全部为原生可编辑层。仅用 get_canvas 核实来源，不调用 view_canvas，不截图，不生成图片。'
            '以下 JSON 中 create_frame 的坐标是页面坐标，其它元素坐标均为新画板局部坐标。'
            '先通过 create_frame 获得真实新画板 id，后续所有 add_gradient_shape、place_image、add_shape、add_text 传 frame 为返回的 id。'
            '先通过 add_gradient_shape 添加无色差纸底，再放照片和其他元素，最后添加所有文字。可将同类调用并行发出，按表中参数逐项创建，不可漏项或合并图层。'
            f'精确规格 {spec}\n完成后导出当前这张手机画板 {WIDTH}×{HEIGHT} 的 1× PNG。'
            '回执成功后直接用文字汇报并结束。')


async def import_external(page):
    package = PACKAGE.read_bytes()
    await page.get_by_test_id('rail-skills').click()
    await page.get_by_test_id('skills-create-menu').click()
    await page.get_by_test_id('skills-import').click()
    await page.get_by_test_id('skill-import-zip-input').set_input_files({
        'name': f'{SLUG}.zip','mimeType':'application/zip','buffer':package,
    })
    await page.get_by_test_id('skill-import-dialog').wait_for(state='detached')
    await page.keyboard.press('Escape')
    card = page.get_by_test_id('skills-group-yours').locator(f'[data-testid="skills-wall-card"][data-skill="{SLUG}"]')
    await card.get_by_role('heading',name=SKILL_NAME).click()
    await expect(page.get_by_test_id('composer-skill-chip')).to_contain_text(SKILL_NAME)
    return sha256(package).hexdigest()


def validate_mobile(state, frame, anchor):
    boxes, labels, buttons = design()
    children = {key:shape for key,shape in state.items() if shape.get('parentId') == frame}
    photos = [s for s in children.values() if s['type']=='image']
    photo, = photos
    assert photo['props']['assetId'] == state[anchor]['props']['assetId']
    assert (photo['x'],photo['y']) == PHOTO[:2] and photo['props']['w'] == PHOTO[2]
    assert abs(photo['props']['h'] - PHOTO[3]) < .01
    actual_crop = photo['props']['crop']
    assert actual_crop['topLeft']['x'] == CROP['left'] and actual_crop['bottomRight']['x'] == CROP['right']
    assert abs(actual_crop['topLeft']['y']-CROP['top']) < .00007
    assert abs(actual_crop['bottomRight']['y']-CROP['bottom']) < .00007
    measured = {s['props']['text']:s for s in children.values() if s['type']=='ca-text'}
    assert len(measured) == len(labels)
    for spec in labels:
        known = measured[spec['text']]
        props = known['props']
        assert (known['x'],known['y'],props['w'],props['size'],props['weight']) == (spec['x'],spec['y'],spec['width'],spec['font_size'],spec['font_weight']), (spec,known)
        assert props['color'].upper() == spec['color'] and props['align'] == spec['align']
    rects = {(s['x'],s['y'],s['props']['w'],s['props']['h']):s for s in children.values() if s['type']=='ca-shape'}
    assert len(rects) == len(boxes)
    for index, spec in enumerate(boxes):
        rect = tuple(spec[key] for key in ('x','y','width','height'))
        shape = rects[rect]
        if index == 0:
            assert shape['props']['fillType'] == 'linear'
            assert shape['props']['stops'] == [{'offset':0,'color':PAPER},{'offset':1,'color':PAPER}]
        else:
            assert shape['props']['fill'].upper() == spec['fill']
        if 'stroke' in spec:
            assert shape['props']['stroke'].upper() == spec['stroke']
    assert len(children) == len(boxes) + len(labels) + 1
    return children, measured, buttons


def check_lines(lines, buttons):
    for label, line in lines.items():
        assert line and len(line) <= (2 if label ==TAG_EN else 1), (label,line)
        assert all(-.2 <= p[0] < p[2] <= WIDTH+.2 and -.2 <= p[1] < p[3] <= HEIGHT+.2
                   for p in line), (label,line)
    assert max(r[3] for r in lines[TAG_EN]) + 7 <= PHOTO[1], lines[TAG_EN]
    nav = [lines[label][0] for label in NAV]
    gaps = [round(b[0]-a[2], 2) for a,b in zip(nav,nav[1:])]
    assert min(gaps) >= 7, gaps
    for label,(x,y,w,h) in zip(CTA,buttons):
        line, = lines[label]
        assert h>=44 and x<=line[0]<line[2]<=x+w and y<=line[1]<line[3]<=y+h, (label,line)
    for zh,en in SPECS:
        assert lines[zh][0][3] <= lines[en][0][1], (zh,lines[zh],lines[en])
    return gaps


def join_text_rows(rectangles):
    # A browser Range can return several horizontal fragments belonging to the same rendered line.
    rows = []
    for left, top, right, bottom in sorted(rectangles, key=lambda r: (r[1], r[0])):
        if rows and abs(rows[-1][1]-top) < .75:
            x0, y0, x1, y1 = rows[-1]
            rows[-1] = [min(left,x0), min(top,y0), max(right,x1), max(bottom,y1)]
        else:
            rows.append([left,top,right,bottom])
    return rows


async def test_imported_skill_builds_mobile(local_app,mock_ws,ws_forward,traced_live_model,monkeypatch):
    frozen = json.loads((BASELINE/'delivery-proof.json').read_text())
    desktop_bytes = (BASELINE/'model-export.png').read_bytes()
    assert sha256(desktop_bytes).hexdigest()==frozen['png_sha256']
    assert sha256(SOURCE.read_bytes()).hexdigest()==SOURCE_SHA
    records = frozen['frame_and_children']
    desktop, = [k for k,s in records.items() if s['type']=='frame']
    desktop_photo, = [k for k,s in records.items() if s['type']=='image']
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
            skill_sha = await import_external(page)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands,'_open_pages',lambda:dict(shared.mcp_commands._pages))
            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files(str(SOURCE))
            await page.wait_for_function(r"""() => window.__caEditor.getCurrentPageShapes().some(s =>
                s.type === 'image' && /\/view[?]/.test(window.__caEditor.getAsset(s.props.assetId)?.props.src || ''))""")
            anchor = await page.evaluate("""({records, desktop, photo, anchorId}) => {
              const editor = window.__caEditor
              const source = editor.getCurrentPageShapes().find(s => s.type === 'image')
              records[desktop].parentId = editor.getCurrentPageId()
              delete records[desktop].meta.exported
              records[photo].props.assetId = source.props.assetId
              editor.store.put([{...source, id: anchorId}, ...Object.values(records)])
              editor.deleteShapes([source.id])
              editor.select(desktop)
              return anchorId
            }""",{'records':records,'desktop':desktop,'photo':desktop_photo,'anchorId':REFERENCE_ID})
            project = parse_qs(urlsplit(page.url).query)['project'][0]
            endpoint = urljoin(page.url,f'/api/comfyart/mcp?project={project}')
            store_url = urljoin(page.url,f'/api/comfyart/projects/{project}')
            baseline, _ = await canvas_fixture.public_export(page,endpoint,{'id':desktop,'width':SIZE[0],'height':SIZE[1]})
            desktop_before_png = await png_bytes(page,baseline,desktop,monkeypatch)
            (shared.OUT/'desktop-before.png').write_bytes(desktop_before_png)
            before = await canvas_fixture.wait_saved(page,store_url,[desktop_photo,desktop,anchor],canvas_fixture.frame_delivery(baseline))
            assert before[desktop_photo]['props']['assetId'] == before[anchor]['props']['assetId']
            for key in records.keys()-{desktop,desktop_photo}:
                assert authored_record(before[key]) == authored_record(records[key]), key
            result,final = await run_composer(page,prompt(anchor,(before[desktop]['x'],before[desktop]['y'])),calls,skill_id=SLUG)
            frame = result['id']
            assert frame!=desktop
            monkeypatch.setattr(canvas_fixture,'PUBLISHED_CROP_SHA',result['sha256'])
            mobile_size=[WIDTH,HEIGHT]
            native_png = await canvas_fixture.mcp_png(page,result,frame,mobile_size)
            (shared.OUT/'model-export.png').write_bytes(native_png)
            state = await canvas_fixture.wait_saved(page,store_url,[anchor,frame,desktop],canvas_fixture.frame_delivery(result))
            assert state[anchor]==before[anchor]
            assert {k for k,s in state.items() if s.get('type')=='frame'}=={desktop,frame}
            for key in records.keys()-{desktop}:
                assert authored_record(state[key])==authored_record(before[key]), key
            assert (state[frame]['props']['w'],state[frame]['props']['h'])==(WIDTH,HEIGHT)
            children,labels,buttons = validate_mobile(state,frame,anchor)
            await page.evaluate('id => { window.__caEditor.select(id) }',frame)
            rects = await page.evaluate(MEASURE,{'frame':frame,'ids':[s['id'] for s in labels.values()]})
            lines = {label:join_text_rows(rects[s['id']]) for label,s in labels.items()}
            gaps = check_lines(lines,buttons)
            await canvas_fixture.reopen_project(page,f'{local_app}?project={project}',ws_forward,[desktop,anchor,frame,*children])
            download, elapsed = await canvas_fixture.ui_png(page,frame,mobile_size,'toolbar-reopen')
            assert download==native_png
            desktop_after,_ = await canvas_fixture.public_export(page,endpoint,{'id':desktop,'width':SIZE[0],'height':SIZE[1]})
            assert await png_bytes(page,desktop_after,desktop,monkeypatch)==desktop_before_png
            skill_read = any(c['name']=='skill' and c['args'].get('action')=='read' and c['ok'] for c in calls)
            assert skill_read
            assert not (mock_ws['quotes'] or mock_ws['uploads'] or mock_ws['submits'] or blocked)
            assert final and final['status']=='done',final
            with Image.open(BytesIO(native_png)) as image:
                assert image.size == (WIDTH,HEIGHT)
            shared.save('delivery-proof.json',{'png_sha256':result['sha256'],
                                                'frame_and_children':{k:state[k] for k in (frame,*children)}})
            shared.save('mobile-proof.json',{
                'mobile_size':mobile_size,'desktop_source_png_sha256':frozen['png_sha256'],
                'desktop_replay_png_sha256':sha256(desktop_before_png).hexdigest(),
                'desktop_preserved_exactly':True,'photo_source_sha256':SOURCE_SHA,
                'photo_exact_asset_crop':CROP,'photo_bounds':PHOTO,'text_layers':len(labels),
                'text_bounds':lines,'navigation_ink_gaps_px':gaps,'cta_frames':buttons,
                'png_sha256':result['sha256'],'same_after_native_toolbar_reopen':True,
                'native_toolbar_export_ms':elapsed,'status':final['status'],
                'media_tasks':0,'language_usage':receipts,'imported_skill_read':skill_read,'imported_skill_zip_sha256':skill_sha,
            })
        finally:
            await browser.close()
