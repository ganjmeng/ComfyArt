"""Move the same full SONA photo inboard and compare two editable canvas backgrounds."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import parse_qs, urljoin, urlsplit

import numpy as np
from PIL import Image
from playwright.async_api import async_playwright, expect

import loopback_fixture as shared
from loopback_fixture import local_app, mock_ws, ws_forward
from test_e2e_create_entry_650 import _listing
from test_live_delivery import SOURCE, SOURCE_SHA, SIZE, canvas_fixture, traced_live_model
from test_live_product import run_composer, visual_changes
from test_live_revision import BASELINE, png_bytes
from test_live_spacing import authored_record


VARIANT = os.getenv('SONA_INSET_VARIANT', 'warm')
FROM = (644, 134, 1280, 610)
TO = (616, 134, 1252, 610)
BACKGROUNDS = {'warm': '#F3F0EA', 'neutral': '#EEF0F1', 'shadow': '#EEF0F1'}
SHADOW_STRIP_X = 1204
SKILL_PATH = os.getenv('SONA_SKILL_ZIP')
SKILL_SLUG = 'non-destructive-photo-finishing'
SKILL_TITLE = 'Non-destructive Photo Finishing'


async def import_external_skill(page):
    package = Path(SKILL_PATH).read_bytes()
    await page.get_by_test_id('rail-skills').click()
    await page.get_by_test_id('skills-create-menu').click()
    await page.get_by_test_id('skills-import').click()
    await page.get_by_test_id('skill-import-zip-input').set_input_files({
        'name': f'{SKILL_SLUG}.zip', 'mimeType': 'application/zip', 'buffer': package,
    })
    await page.get_by_test_id('skill-import-dialog').wait_for(state='detached')
    await page.keyboard.press('Escape')
    card = page.get_by_test_id('skills-group-yours').locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL_SLUG}"]')
    await card.get_by_role('heading', name=SKILL_TITLE).click()
    await expect(page.get_by_test_id('composer-skill-chip')).to_contain_text(SKILL_TITLE)
    return sha256(package).hexdigest()


def shadow_arguments(frame):
    offsets = (0, .30, .55, .82, 1)
    stops = [{'offset': offset, 'color': '#EEF0F1' + alpha}
             for offset, alpha in zip(offsets, ('00', '20', '80', 'E5', 'FF'))]
    return {'kind': 'rect', 'frame': frame, 'x': SHADOW_STRIP_X, 'y': TO[1],
            'width': TO[2]-SHADOW_STRIP_X, 'height': TO[3]-TO[1],
            'gradient': {'type': 'linear', 'angle': 0, 'stops': stops}}


def board_request(frame, photo, divider, paper, origin):
    finish = ('完成后导出当前画板 1280×720 的 1× PNG。导出工具回执成功后直接用文字汇报并结束，'
              '不要调用 view_canvas、不截图、不生成图片。')
    if VARIANT == 'shadow':
        geometry = json.dumps(shadow_arguments(frame), separators=(',', ':'))
        return (f'精修现有 SONA Mini 2 可编辑画板 {frame}。保留照片、投影主体和全部文字。'
                f'只处理便于衔接投影的照片最右侧 48 个画板像素。先用 get_canvas 读取实际画板，'
                f'然后调用一次共享 add_gradient_shape，使用以下完整 JSON {geometry}。'
                '坐标是此画板局部坐标，参数中的渐变包含透明度。其余内容不变。' + finish)
    original_x, _ = origin
    updates = [{'id': photo, 'x': original_x + TO[0]}, {'id': divider, 'opacity': 0}]
    if VARIANT == 'neutral':
        updates.append({'id': paper, 'color': BACKGROUNDS[VARIANT]})
    commands = json.dumps({'updates': updates}, separators=(',', ':'))
    return (f'精修现有 SONA Mini 2 的 1280×720 可编辑画板 {frame}。照片宽高、实际像素、完整原图和所有文字层都保留。'
            f'把原照片左移 28 个画板像素，让右边有 28 像素页面留白，并隐藏原分隔线，保留其 ID。'
            f'{"原有纸底改成浅雾灰，颜色 #EEF0F1。" if VARIANT == "neutral" else "原纸底不改。"}'
            f'用 get_canvas 核实图层后，在一次 update_shapes 中用这些精确参数 {commands}。'
            '参数里的 x 已换算成页面坐标，不再做转换。只用 get_canvas、update_shapes、export_artboard。' + finish)


async def test_real_inset_preserves_entire_photo(local_app, mock_ws, ws_forward, traced_live_model, monkeypatch):
    saved = json.loads((BASELINE / 'delivery-proof.json').read_text())
    before_png = (BASELINE / 'model-export.png').read_bytes()
    records = saved['frame_and_children']
    frame, = [key for key, s in records.items() if s['type'] == 'frame']
    photo, = [key for key, s in records.items() if s['type'] == 'image']
    lines = [(key, s) for key, s in records.items() if s['type'] == 'ca-shape']
    divider, = [key for key, s in lines if (s['x'], s['y'], s['props']['w'], s['props']['h']) == (640, 150, 1, 419)]
    paper, = [key for key, s in lines if (s['x'], s['y'], s['props']['w'], s['props']['h']) == (0, 0, 1280, 720)]
    assert VARIANT in BACKGROUNDS
    assert sha256(before_png).hexdigest() == saved['png_sha256']
    assert sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA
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
            skill_sha = None
            if SKILL_PATH:
                skill_sha = await import_external_skill(page)
            else:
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
            task = board_request(frame, photo, divider, paper, origin)
            if skill_sha:
                task = '使用所选外部技能，先用 skill(action=read) 读取这个技能，再按要求完成局改。' + task
            result, final = await run_composer(page, task, calls, skill_id=SKILL_SLUG if skill_sha else None)
            revised = await png_bytes(page, result, frame, monkeypatch)
            (shared.OUT / 'model-export.png').write_bytes(revised)
            state = await canvas_fixture.wait_saved(page, store_url, [photo, frame, anchor],
                                                    canvas_fixture.frame_delivery(result))
            child_ids = {key for key, shape in state.items() if shape.get('parentId') == frame}
            previous_children = set(records) - {frame}
            assert previous_children <= child_ids
            new_ids = child_ids - previous_children
            if VARIANT == 'shadow':
                strip, = [state[key] for key in new_ids]
                spec = shadow_arguments(frame)
                assert (strip['x'], strip['y'], strip['props']['w'], strip['props']['h']) == (
                    spec['x'], spec['y'], spec['width'], spec['height'])
                assert strip['type'] == 'ca-shape' and strip['props']['kind'] == 'rect'
                assert strip['props']['fillType'] == 'linear' and strip['props']['angle'] == 0
                assert strip['props']['stops'] == spec['gradient']['stops']
            else:
                assert not new_ids
            assert state[photo] == {**prior[photo], 'x': TO[0]}
            assert state[divider] == {**prior[divider], 'opacity': 0}
            assert state[anchor] == prior[anchor]
            expected_color = BACKGROUNDS[VARIANT]
            assert state[paper] == {**prior[paper], 'props': {**prior[paper]['props'], 'fill': expected_color}}
            for key in previous_children - {photo, divider, paper}:
                assert authored_record(state[key]) == authored_record(prior[key]), key
            ink_count = sum(state[key]['type'] == 'ca-text' for key in child_ids)
            shade = tuple(int(expected_color[i:i+2], 16) for i in (1, 3, 5))
            with Image.open(BytesIO(before_png)) as before, Image.open(BytesIO(revised)) as after:
                a, b = before.convert('RGBA'), after.convert('RGBA')
                starting_bounds = TO if VARIANT == 'shadow' else FROM
                old_photo, new_photo = a.crop(starting_bounds), b.crop(TO)
                left, right = (np.asarray(image, dtype='int16') for image in (old_photo, new_photo))
                if VARIANT == 'shadow':
                    assert visual_changes(a, b, ((SHADOW_STRIP_X, TO[1], TO[2], TO[3]),)) is not None
                    protected = SHADOW_STRIP_X - TO[0]
                    left, right = left[:, :protected], right[:, :protected]
                    assert np.array_equal(left, right)
                delta = np.max(np.abs(left-right), axis=2)
                inner = delta[1:-1, 1:-1]
                # Moving a composited layer can shift its Chromium sampling seams. Guard the
                # ratio and magnitude while the asset, crop and authored geometry match exactly.
                inner_different = int(np.count_nonzero(inner))
                assert inner_different <= inner.size * 0.0015 and inner.max() <= 12
                assert delta.max() <= 12
                if VARIANT == 'warm':
                    assert visual_changes(a, b, ((616, 134, 1280, 610),)) is not None
                side = b.crop((1252, 134, 1280, 610))
                assert side.getextrema() == tuple((channel, channel) for channel in (*shade, 255))
                after.resize((640, 360), Image.Resampling.LANCZOS).save(shared.OUT / 'model-export-640.png')
            await canvas_fixture.reopen_project(page, f'{local_app}?project={project}', ws_forward,
                                                 [frame, anchor, *child_ids])
            downloaded, elapsed = await canvas_fixture.ui_png(page, frame, SIZE, 'toolbar-reopen')
            assert downloaded == revised
            assert not (mock_ws['quotes'] or mock_ws['uploads'] or mock_ws['submits'] or blocked)
            assert final and final['status'] == 'done', final
            skill_read = any(call['name'] == 'skill' and call['args'].get('action') == 'read' and call['ok']
                             for call in calls)
            if skill_sha:
                assert skill_read
            shared.save('delivery-proof.json', {'png_sha256': result['sha256'],
                                                'frame_and_children': {k: state[k] for k in {frame, *child_ids}}})
            shared.save('inset-proof.json', {
                'variant': VARIANT, 'source_sha256': SOURCE_SHA, 'baseline_sha256': saved['png_sha256'],
                'export_sha256': result['sha256'], 'same_photo_shape_and_full_source': True,
                'compared_photo_pixels': int(delta.size), 'unchanged_photo_pixels': int(delta.size-np.count_nonzero(delta)),
                'inner_photo_pixels': int(inner.size), 'inner_photo_pixels_different': inner_different,
                'maximum_photo_channel_difference': int(delta.max()),
                'photo_before_bounds': starting_bounds, 'photo_after_bounds': TO, 'right_margin_px_1x': SIZE[0]-TO[2],
                'text_ids_and_authored_props_unchanged': ink_count, 'background': expected_color,
                'optional_editable_shadow_strip': [SHADOW_STRIP_X, TO[1], TO[2], TO[3]] if VARIANT == 'shadow' else None,
                'outside_photo_change_only': VARIANT in ('warm', 'shadow'), 'agent_final_status': final['status'],
                'same_png_after_ui_reopen': True, 'toolbar_elapsed_ms': elapsed,
                'paid_media_tasks': 0, 'language_usage': receipts,
                'imported_skill_sha256': skill_sha, 'imported_skill_read': skill_read,
            })
        finally:
            await browser.close()
