"""Real SONA photo placement and editable photo-edge gradients through shared canvas tools."""
from hashlib import sha256
from io import BytesIO
import json
import os
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from PIL import Image, ImageChops, ImageDraw
from playwright.async_api import async_playwright

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_e2e_create_entry_650 import _listing
from test_live_delivery import SOURCE, SOURCE_SHA, SIZE, canvas_fixture, traced_live_model
from test_live_revision import BASELINE, png_bytes
from test_live_spacing import authored_record


PHASE = os.getenv('SONA_PRODUCT_PHASE', 'scale')
DRIVER = os.getenv('SONA_PRODUCT_DRIVER', 'composer')
GRADIENT_TOOL = os.getenv('SONA_GRADIENT_TOOL', 'add_shape')
PHOTO = (644, 134, 636, 476)
EYEBROW = '便携无线音箱 / PORTABLE SPEAKER'
EYEBROW_COPY = '桌面蓝牙音箱 / DESKTOP SPEAKER'
EYEBROW_COLOR = '#46413A'
EYEBROW_SIZE = 18
EYEBROW_Y = 144
PAPER = '#F3F0EA'
CORE = (800, 249, 1180, 523)
# Frame-local values. The three gradients cover the photo margin and end outside its subject.
FADES = ((644, 134, 92, 476, 0), (644, 134, 636, 110, 90), (644, 526, 636, 84, -90))
STOP_COLORS = (PAPER, PAPER+'F0', PAPER+'A0', PAPER+'48', PAPER+'08', PAPER+'00')
STOP_OFFSETS = (0, 0.15, 0.38, 0.65, 0.85, 1)
STOPS = [{'offset': offset, 'color': color} for offset, color in zip(STOP_OFFSETS, STOP_COLORS)]


def visual_changes(before, after, allowed):
    diff = ImageChops.difference(before, after)
    accepted = Image.new('L', before.size, 0)
    draw = ImageDraw.Draw(accepted)
    for left, top, right, bottom in allowed:
        draw.rectangle((left, top, right - 1, bottom - 1), fill=255)
    outside = Image.composite(Image.new('RGBA', before.size), diff, accepted)
    assert outside.getbbox(alpha_only=False) is None, outside.getbbox(alpha_only=False)
    return diff.getbbox(alpha_only=False)


def check_text(state, prior, text, *, eyebrow):
    amended = authored_record(state[text])
    original = authored_record(prior[text])
    if eyebrow:
        assert amended['props']['text'] == EYEBROW_COPY
        assert amended['props']['size'] == EYEBROW_SIZE
        assert amended['props']['color'].upper() == EYEBROW_COLOR
        assert amended['y'] == EYEBROW_Y
        amended = {**amended, 'y': original['y'], 'props': {**amended['props'],
                   'size': original['props']['size'], 'color': original['props']['color'],
                   'text': original['props']['text'], 'rich': original['props']['rich']}}
    assert amended == original


def board_prompt(frame, photo, eyebrow, divider, origin):
    start = f'精修当前唯一的 SONA Mini 2 原生画板。画板 ID {frame}，页面原点 {origin}。不要生成图片，不调用 view_canvas 或截图工具，读 get_canvas 验证图层。除下文明确列出的编辑外，保持页面和其他文字。'
    close = '完成后导出当前画板 1280×720 的 1× PNG。看到导出成功即可简短结束。'
    if PHASE == 'scale':
        x, y, w, h = PHOTO
        return start + f'\n把原产品照片 {photo} 等比放大为 {w}×{h}，画板局部 x={x}、y={y}，保留同一照片 ID 和完整源图。把现有眉标「{EYEBROW}」{eyebrow} 改回简报原有品类「{EYEBROW_COPY}」，字号 {EYEBROW_SIZE}px，颜色 {EYEBROW_COLOR}，画板局部 y={EYEBROW_Y}，其他属性不变。用一次 update_shapes 的数组同时改两层，x/y 用页面坐标，先加上画板原点。没有新建图层。\n' + close
    steps = '\n'.join(f'{name} {json.dumps(args, separators=(",", ":"))}' for name, args in edge_calls(frame, divider))
    return start + f'\n保留全部文字和原有图层，只用以下精确的原生工具参数做三侧渐变和分隔线隐藏。{GRADIENT_TOOL} 需要把整行 JSON 原样作为参数，包含 frame、width、height 和完整 gradient。禁止创建临时形状或删除图层。\n{steps}\n' + close


def edge_calls(frame, divider):
    yield 'update_shapes', {'updates': [{'id': divider, 'opacity': 0}]}
    for x, y, width, height, angle in FADES:
        yield GRADIENT_TOOL, {'kind': 'rect', 'frame': frame, 'x': x, 'y': y, 'width': width, 'height': height,
                              'gradient': {'type': 'linear', 'angle': angle, 'stops': STOPS}}


async def run_public_edges(page, endpoint, frame, divider):
    trace = []
    for index, (name, args) in enumerate(edge_calls(frame, divider)):
        response = await page.request.post(endpoint, data={
            'jsonrpc': '2.0', 'id': f'qa-edge-{index}', 'method': 'tools/call',
            'params': {'name': name, 'arguments': args},
        })
        reply = await response.json()
        assert response.ok and 'error' not in reply and not reply['result']['isError'], reply
        trace.append({'name': name, 'arguments': args, 'result': reply['result']['content'][0]['text']})
    result, _ = await canvas_fixture.public_export(page, endpoint, {
        'id': frame, 'width': SIZE[0], 'height': SIZE[1],
    })
    shared.save('public-mcp-timeline.json', trace)
    return result, None


async def run_composer(page, prompt, calls, *, skill_id=None):
    await page.locator('.ca-composer__input').fill(prompt)
    async with page.expect_response(lambda response: response.request.method == 'POST' and
                                    response.url.endswith('/send')) as sent:
        await page.locator('button.ca-composer__slot[data-slot=send]').click()
    response = await sent.value
    assert response.ok
    if skill_id is not None:
        assert response.request.post_data_json['skill_id'] == skill_id
        shared.save('composer-skill-receipt.json', {'skill_id': skill_id, 'http': response.status})
    chat = urlsplit(response.url).path.split('/')[-2]

    def ended():
        messages = [msg for msg in shared.chat_store.list_messages(chat) if msg['role'] == 'assistant']
        return messages[-1] if messages and messages[-1]['status'] != 'streaming' else None

    def exports():
        return [call['result'] for call in calls if call['name'] == 'export_artboard' and call['ok']]

    await shared._wait(lambda: exports() or ended(), timeout=150)
    final = await shared._wait(ended, timeout=60)
    shared.save('revision-message.json', final or {})
    assert exports(), final
    return exports()[-1], final


async def test_real_photo_fit(local_app, mock_ws, ws_forward, traced_live_model, monkeypatch):
    saved = json.loads((BASELINE / 'delivery-proof.json').read_text())
    before_png = (BASELINE / 'model-export.png').read_bytes()
    records = saved['frame_and_children']
    frame, = [key for key, shape in records.items() if shape['type'] == 'frame']
    photo, = [key for key, shape in records.items() if shape['type'] == 'image']
    eyebrow, = [key for key, shape in records.items() if shape['props'].get('text') ==
                (EYEBROW if PHASE == 'scale' else EYEBROW_COPY)]
    divider, = [key for key, shape in records.items() if shape['type'] == 'ca-shape' and
                 (shape['x'], shape['y'], shape['props']['w'], shape['props']['h']) == (640, 150, 1, 419)]
    assert sha256(before_png).hexdigest() == saved['png_sha256']
    assert sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA
    assert PHASE in ('scale', 'fade')
    assert DRIVER == 'composer' or (PHASE, DRIVER) == ('fade', 'mcp')
    receipts, blocked, calls = traced_live_model

    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path='/usr/bin/chromium')
        try:
            context = await browser.new_context(viewport={'width': 1440, 'height': 900}, locale='zh-CN',
                                                service_workers='block', accept_downloads=True)
            await context.route(re.compile(r'^https?://(?!127\.0\.0\.1(:|/))'), lambda route: route.abort())
            await context.route_web_socket(re.compile(r'/ws(\?|$)'), lambda socket: ws_forward.append(socket))
            page = await context.new_page()
            await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
            await page.route('**/api/userdata?dir=*', _listing)
            await page.goto(local_app)
            await page.get_by_test_id('rail-new').click()
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands, '_open_pages', lambda: dict(shared.mcp_commands._pages))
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
            }""", {'records': records, 'frame': frame, 'photo': photo})
            project = parse_qs(urlsplit(page.url).query)['project'][0]
            endpoint = urljoin(page.url, f'/api/comfyart/mcp?project={project}')
            store_url = urljoin(page.url, f'/api/comfyart/projects/{project}')
            baseline_export, _ = await canvas_fixture.public_export(page, endpoint, {
                'id': frame, 'width': SIZE[0], 'height': SIZE[1],
            })
            assert await png_bytes(page, baseline_export, frame, monkeypatch) == before_png
            prior = await canvas_fixture.wait_saved(page, store_url, [photo, frame, anchor],
                                                    canvas_fixture.frame_delivery(baseline_export))
            origin = (prior[frame]['x'], prior[frame]['y'])
            if DRIVER == 'mcp':
                result, final = await run_public_edges(page, endpoint, frame, divider)
            else:
                result, final = await run_composer(page, board_prompt(frame, photo, eyebrow, divider, origin), calls)
            revised = await png_bytes(page, result, frame, monkeypatch)
            (shared.OUT / 'model-export.png').write_bytes(revised)
            state = await canvas_fixture.wait_saved(page, store_url, [photo, frame, anchor],
                                                    canvas_fixture.frame_delivery(result))
            child_ids = {key for key, shape in state.items() if shape.get('parentId') == frame}
            original_children = set(records) - {frame}
            assert original_children <= child_ids
            new_ids = child_ids - original_children
            assert state[anchor] == prior[anchor]
            p = state[photo]
            assert (p['x'], p['y'], p['props']['w'], p['props']['h']) == PHOTO
            assert {k: v for k, v in p['props'].items() if k not in ('w', 'h')} == {
                k: v for k, v in prior[photo]['props'].items() if k not in ('w', 'h')}
            assert p['props']['assetId'] == state[anchor]['props']['assetId']
            text_ids = {key for key in child_ids if state[key]['type'] == 'ca-text'}
            assert text_ids == {key for key in records if records[key]['type'] == 'ca-text'}
            for key in text_ids:
                check_text(state, prior, key, eyebrow=PHASE == 'scale' and key == eyebrow)
            protected = original_children - text_ids - {photo, divider}
            for key in protected:
                assert authored_record(state[key]) == authored_record(prior[key]), key
            if PHASE == 'scale':
                assert not new_ids and state[divider] == prior[divider]
                regions = ((74, 140, 540, 175), (640, 132, 1280, 612))
            else:
                assert p == prior[photo]
                assert state[divider] == {**prior[divider], 'opacity': 0}
                assert len(new_ids) == len(FADES)
                found = []
                for key in new_ids:
                    shape = state[key]
                    assert shape['type'] == 'ca-shape' and shape['props']['kind'] == 'rect'
                    assert shape['props']['fillType'] == 'linear'
                    assert [{**stop, 'color': stop['color'].upper()} for stop in shape['props']['stops']] == STOPS
                    found.append((shape['x'], shape['y'], shape['props']['w'], shape['props']['h'], shape['props']['angle']))
                assert set(found) == set(FADES), found
                regions = ((638, 132, 1280, 244), (638, 244, 736, 526), (638, 526, 1280, 612))
            with Image.open(BytesIO(before_png)) as before, Image.open(BytesIO(revised)) as after:
                a, b = before.convert('RGBA'), after.convert('RGBA')
                box = visual_changes(a, b, regions)
                assert box is not None
                if PHASE == 'fade':
                    assert a.crop(CORE).tobytes() == b.crop(CORE).tobytes()
                after.resize((640, 360), Image.Resampling.LANCZOS).save(shared.OUT / 'model-export-640.png')
            await canvas_fixture.reopen_project(page, f'{local_app}?project={project}', ws_forward,
                                                 [frame, anchor, *child_ids])
            ui, elapsed = await canvas_fixture.ui_png(page, frame, SIZE, 'toolbar-reopen')
            assert ui == revised
            assert not (mock_ws['quotes'] or mock_ws['uploads'] or mock_ws['submits'] or blocked)
            shared.save('delivery-proof.json', {'frame_and_children': {k: state[k] for k in {frame, *child_ids}},
                                                'png_sha256': result['sha256']})
            shared.save('product-proof.json', {
                'phase': PHASE, 'driver': DRIVER, 'gradient_tool': GRADIENT_TOOL,
                'source_sha256': SOURCE_SHA, 'baseline_sha256': saved['png_sha256'],
                'export_sha256': result['sha256'], 'same_original_image_id_and_crop': True,
                'same_bytes_after_reopen': True, 'unchanged_text_ids': len(text_ids),
                'approved_eyebrow_copy': EYEBROW_COPY,
                'placed_photo_rect': PHOTO, 'gradient_shape_count': len(new_ids),
                'approved_change_regions_1x': regions, 'outside_regions_rgba_changes': 0,
                'changed_box': box, 'tool_elapsed_ms': elapsed, 'local_media_tasks': 0,
                'product_core_unchanged': CORE if PHASE == 'fade' else None,
                'provider_usage': receipts, 'agent_final_status': final['status'] if final else None,
            })
            if DRIVER == 'composer':
                assert final and final['status'] == 'done', final
            else:
                assert not receipts
        finally:
            await browser.close()
