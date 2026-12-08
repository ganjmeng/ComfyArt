"""Native proof for exact editable panels, editable text, and geometrically empty avatar regions."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urljoin

from PIL import Image
from playwright.async_api import async_playwright

from ComfyArt.api import mcp_commands
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

OUT = Path(os.environ['LAYOUT_OUT'])
SPEC = json.loads(Path(__file__).with_name('LAYOUT.json').read_text())


async def test_exact_editable_direction_panels(app_url, mock_ws, ws_forward):
    write_settings(**{'enable-mcp': True})
    width, height = SPEC['canvas']
    w, h = SPEC['strip']
    assert width == 2048 and height == 1536 and w == h * 4
    async with async_playwright() as launcher:
        browser = await launcher.chromium.launch(executable_path='/usr/bin/chromium')
        context = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='en-US', service_workers='block')
        await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
        await context.route_web_socket(re.compile(r'/ws([?]|$)'), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.e2e','1')")
        await page.goto(app_url + '?project=editable-directions&new=1')
        await page.wait_for_function('() => !!window.__caEditor')
        project, _ = await _bind_open_project(page)

        async def call(tool, args):
            return await mcp_commands.submit_command(tool, args, project)

        async def rect(frame, x, y, w, h, fill, kind='rect'):
            return (await call('add_shape', {
                'frame':frame, 'kind':kind, 'x':x, 'y':y, 'width':w, 'height':h, 'fill':fill,
            }))['id']

        async def text(frame, value, x, y, w, size, color):
            return (await call('add_text', {
                'frame':frame, 'text':value, 'x':x, 'y':y, 'width':w, 'font_size':size,
                'font':'Arial', 'color':color,
            }))['id']

        board = (await call('create_frame', {'name':'Direction board', 'x':0, 'y':0, 'width':width, 'height':height}))['id']
        await rect(board, 0, 0, width, height, '#f4f7fb')
        panels, editable_ids, accents = [], [], []
        for direction in SPEC['directions']:
            x, y = SPEC['x'], direction['y']
            role = direction['id']
            await text(board, role, 36, y + 22, 56, 27, '#1e3449')
            panel = await rect(board, x, y, w, h, direction['background'])

            async def panel_rect(lx, ly, pw, ph, fill, kind='rect'):
                return await rect(board, x+lx, y+ly, pw, ph, fill, kind)

            async def panel_text(value, lx, ly, pw, size, color):
                return await text(board, value, x+lx, y+ly, pw, size, color)

            theme = []
            if role == 'A':
                for x1 in (70, 180, 290, 400, 510, 620):
                    theme.append(await panel_rect(x1, 30, 2, 100, '#1d4564'))
                theme.append(await panel_rect(500, h-52, w-560, 3, direction['accent']))
            elif role == 'B':
                for j in range(5):
                    theme.append(await panel_rect(1500 + j*58, 204+j*30, 39, 174-j*20, direction['accent']))
                theme.append(await panel_rect(502, 62, 4, 202, '#79ccec'))
            else:
                for j in range(16):
                    x1, y1 = 488 + 76*j, 352 - round(288*(max(0,j-10)/5)**1.8)
                    theme.append(await panel_rect(x1, y1, 8, 8, '#176bb1' if j < 6 else direction['accent'], 'ellipse'))
                for j in range(5):
                    theme.append(await panel_rect(1580+j*40, 57, 2, 142, '#135992'))
            ids = [
                await panel_text(SPEC['copy'][0], 645, 92, 940, 56, '#ffffff'),
                await panel_text(SPEC['copy'][1], 645, 166, 1020, 34, '#81d9ff'),
                await panel_text(SPEC['copy'][2], 645, 230, 1130, 38, '#ffffff'),
            ]
            panels.append({'role':role,'id':panel,'box':[x,y,w,h],'text_ids':ids})
            editable_ids.extend(ids)
            accents.extend(theme)
        canvas = (await call('get_canvas', {}))['shapes']
        known = {shape['id']:shape for shape in canvas}
        assert not any(shape['type'] in {'image','generator','generating'} for shape in canvas)
        for record in panels:
            frame = known[record['id']]
            assert frame['type'] == 'ca-shape' and frame['frame'] == board
            assert [frame[k] for k in ('x','y','width','height')] == record['box']
            for shape_id, value in zip(record['text_ids'], SPEC['copy'], strict=True):
                shape = known[shape_id]
                assert shape['type'] == 'ca-text' and shape['frame'] == board and shape['name'] == value
                assert shape['x'] >= frame['x'] + w/3 and shape['x'] + shape['width'] <= frame['x'] + w

        async def saved(ids):
            return await page.wait_for_function('''async ([url, ids]) => {
              const response = await fetch(url);
              if (!response.ok) return false;
              const data = await response.text();
              return ids.every(id => data.includes(id));
            }''', arg=[urljoin(app_url, f'/api/comfyart/projects/{project}'), ids], timeout=10000)

        changed = await call('update_shapes', {'updates':[{'id':editable_ids[0], 'text':'Alex Chen • QA'}]})
        assert changed['updated'] == [editable_ids[0]]
        assert next(shape['name'] for shape in (await call('get_canvas', {}))['shapes'] if shape['id'] == editable_ids[0]) == 'Alex Chen • QA'
        await call('update_shapes', {'updates':[{'id':editable_ids[0], 'text':SPEC['copy'][0]}]})
        await call('focus', {'ids':[board]})
        await page.screenshot(path=OUT/'native-editable-board.png', animations='disabled')
        await page.locator('.ca-toolbar--frame').get_by_title('Export Artboard', exact=True).click()
        await page.get_by_role('button', name='1x', exact=True).click()
        async with page.expect_download() as event:
            await page.locator('.ca-panel__foot .ca-panel__primary').click()
        ui_export = OUT/'board-ui-1x.png'
        await (await event.value).save_as(ui_export)
        with Image.open(ui_export) as ui_image:
            ui_pixels = list(ui_image.size)
        # Match the shared compose render path: native rasterization with an explicit bitmap pixel ratio.
        render = await page.evaluate('''async frame => {
          const {blob} = await window.__caEditor.toImage([frame], {
            format:'png', background:true, pixelRatio:1, scale:1
          });
          const data = new Uint8Array(await blob.arrayBuffer());
          let out = '';
          for (let i=0; i<data.length; i+=32768) out += String.fromCharCode(...data.subarray(i,i+32768));
          return btoa(out);
        }''', board)
        export = OUT/'board-2048x1536.png'
        export.write_bytes(base64.b64decode(render))
        safe_checks = []
        with Image.open(export) as png:
            assert png.size == tuple(SPEC['canvas'])
            image = png.convert('RGB')
            zone = SPEC['safe_zone']
            for index, panel in enumerate(panels):
                x, y, _, _ = panel['box']
                bounds = (x+zone['x']+2, y+zone['y']+2, x+zone['x']+zone['width']-2, y+zone['y']+zone['height']-2)
                assert len(image.crop(bounds).getcolors()) == 1
                safe_checks.append({'role':panel['role'],'empty_region':bounds,
                                    'background':image.getpixel((bounds[0],bounds[1]))})
        await saved([board,*editable_ids])
        # Verify project persistence, including round-trip reconstruction of the exact panel layers.
        snapshot = await page.request.get(urljoin(app_url, f'/api/comfyart/projects/{project}'))
        assert snapshot.ok
        persisted = (await snapshot.json())['document']['store']
        assert all(key in persisted for key in [board,*editable_ids])
        page_errors = []
        page.on('pageerror', lambda error: page_errors.append(str(error)))
        ws_forward.clear()
        mcp_commands._pages.clear()
        await page.goto(app_url + f'?project={project}')
        reopened = False
        try:
            await page.wait_for_function('ids => ids.every(id => window.__caEditor?.getShape(id))',
                                         arg=editable_ids, timeout=5000)
            await _bind_open_project(page)
            after = {shape['id']:shape for shape in (await call('get_canvas', {}))['shapes']}
            assert all(after[key]['name'] == known[key]['name'] and after[key]['frame'] == known[key]['frame'] for key in editable_ids)
            reopened = True
        finally:
            (OUT/'reopen-observation.json').write_text(json.dumps({
                'stored_editable_text_records': len([key for key in editable_ids if key in persisted]),
                'reopened':reopened, 'page_errors':page_errors,
                'visible_alerts':await page.locator('.ca-toast,[role=alert]').all_inner_texts(),
            }, ensure_ascii=False, indent=2)+'\n')
        assert not mock_ws['quotes'] and not mock_ws['submits']
        receipt = {
            'scope':'native editable layout prototype, source-free', 'pins':json.loads(os.environ['LAYOUT_PINS']),
            'board_pixels':[width,height], 'strips':panels, 'empty_avatar_regions':safe_checks,
            'editable_copy':SPEC['copy'], 'persisted_text_records':len(editable_ids),
            'distinct_native_accent_shapes':len(accents), 'export_sha256':hashlib.sha256(export.read_bytes()).hexdigest(),
            'measurements':'native get_canvas and editor.toImage with pixelRatio 1',
            'artboard_dialog_1x_png_pixels':ui_pixels, 'app_reopen':reopened, 'generator_calls':0,
            'supplier_quotes':0, 'supplier_submits':0, 'provider_fees_usd':0,
        }
        (OUT/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
        await browser.close()
